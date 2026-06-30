"""Капча перед участием (deep-link): защита кнопки «Участвовать» от ботов."""
import logging
import random
import time

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from .. import texts
from ..callbacks import Cap
from ..db import repo
from ..db.models import STATUS_PUBLISHED
from ..keyboards.user_kb import cap_answers_kb, cap_subscribe_kb
from ..services import publisher
from ..services.participation import maybe_autodraw
from ..services.scheduler import DrawScheduler
from ..services.subscription import missing_subscriptions
from ..states import Captcha

logger = logging.getLogger(__name__)
router = Router()

_rng = random.SystemRandom()

# Анти-перебор: лимит неверных ответов на пользователя (вне FSM, чтобы
# повторный /start не сбрасывал счётчик). user_id -> [wrong, window_start, cooldown_until]
_MAX_WRONG = 5
_COOLDOWN = 60.0
_WINDOW = 300.0
_wrong_attempts: dict[int, list[float]] = {}


def _cooldown_left(user_id: int) -> int:
    rec = _wrong_attempts.get(user_id)
    if not rec:
        return 0
    left = rec[2] - time.monotonic()
    return int(left) + 1 if left > 0 else 0


def _register_wrong(user_id: int) -> int:
    """Учитывает неверную попытку, возвращает оставшийся кулдаун в секундах (0 — нет)."""
    now = time.monotonic()
    rec = _wrong_attempts.get(user_id)
    if not rec or now - rec[1] > _WINDOW:
        rec = [0, now, 0.0]
    rec[0] += 1
    if rec[0] >= _MAX_WRONG:
        rec = [0, now, now + _COOLDOWN]
    _wrong_attempts[user_id] = rec
    left = rec[2] - now
    return int(left) + 1 if left > 0 else 0


def _make_challenge() -> tuple[int, int, int, list[int]]:
    a, b = _rng.randint(2, 9), _rng.randint(2, 9)
    answer = a + b
    options = {answer}
    while len(options) < 4:
        cand = answer + _rng.randint(-4, 4)
        if cand > 0 and cand != answer:
            options.add(cand)
    opts = list(options)
    _rng.shuffle(opts)
    return a, b, answer, opts


async def begin(
    message: Message, gid: int, tg_user, session: AsyncSession, bot: Bot, state: FSMContext
) -> None:
    """Запуск проверки: активность → уже участвует? → подписка → капча."""
    left = _cooldown_left(tg_user.id)
    if left > 0:
        await message.answer(texts.CAPTCHA_COOLDOWN.format(sec=left))
        return

    g = await repo.get_giveaway(session, gid)
    if not g or g.status != STATUS_PUBLISHED:
        await message.answer(texts.GIVEAWAY_NOT_ACTIVE_MSG)
        return

    await repo.upsert_user(session, tg_user)

    if await repo.is_participant(session, gid, tg_user.id):
        await message.answer(texts.ALREADY_JOINED_MSG)
        return

    if g.required_channels:
        missing = await missing_subscriptions(bot, tg_user.id, g.required_channels)
        if missing:
            await message.answer(
                texts.NOT_SUBSCRIBED, reply_markup=cap_subscribe_kb(missing, gid)
            )
            return

    a, b, answer, opts = _make_challenge()
    await state.set_state(Captcha.solving)
    await state.update_data(gid=gid, answer=answer)
    await message.answer(
        texts.CAPTCHA_PROMPT.format(a=a, b=b), reply_markup=cap_answers_kb(gid, opts)
    )


@router.callback_query(Cap.filter(F.action == "sub"))
async def on_recheck_subscription(
    callback: CallbackQuery,
    callback_data: Cap,
    session: AsyncSession,
    bot: Bot,
    state: FSMContext,
) -> None:
    await callback.answer()
    # гасим кнопку «продолжить» на старом сообщении, чтобы не плодить капчи
    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except TelegramAPIError:
        pass
    await begin(callback.message, callback_data.gid, callback.from_user, session, bot, state)


@router.callback_query(Captcha.solving, Cap.filter(F.action == "answer"))
async def on_answer(
    callback: CallbackQuery,
    callback_data: Cap,
    session: AsyncSession,
    bot: Bot,
    state: FSMContext,
    scheduler: DrawScheduler,
) -> None:
    data = await state.get_data()
    gid = data.get("gid")
    answer = data.get("answer")
    if gid is None or callback_data.gid != gid:
        await callback.answer()
        return

    # неверный ответ — выдаём новую задачу, участие не засчитываем
    if callback_data.value != answer:
        left = _register_wrong(callback.from_user.id)
        if left > 0:  # исчерпан лимит попыток — кулдаун
            await state.clear()
            try:
                await callback.message.edit_text(
                    texts.CAPTCHA_COOLDOWN.format(sec=left), reply_markup=None
                )
            except TelegramAPIError:
                pass
            await callback.answer(texts.CAPTCHA_WRONG_TOAST, show_alert=True)
            return
        a, b, new_answer, opts = _make_challenge()
        await state.update_data(answer=new_answer)
        try:
            await callback.message.edit_text(
                texts.CAPTCHA_WRONG.format(a=a, b=b), reply_markup=cap_answers_kb(gid, opts)
            )
        except TelegramAPIError:
            pass
        await callback.answer(texts.CAPTCHA_WRONG_TOAST, show_alert=True)
        return

    g = await repo.get_giveaway(session, gid)
    if not g or g.status != STATUS_PUBLISHED:
        await state.clear()
        try:
            await callback.message.edit_text(texts.GIVEAWAY_NOT_ACTIVE_MSG)
        except TelegramAPIError:
            pass
        await callback.answer()
        return

    # повторная проверка подписки на момент засчёта (вдруг отписался, пока решал)
    if g.required_channels:
        missing = await missing_subscriptions(bot, callback.from_user.id, g.required_channels)
        if missing:
            await state.clear()
            try:
                await callback.message.edit_text(
                    texts.NOT_SUBSCRIBED, reply_markup=cap_subscribe_kb(missing, gid)
                )
            except TelegramAPIError:
                pass
            await callback.answer()
            return

    added = await repo.add_participant(session, gid, callback.from_user.id)
    await state.clear()
    if not added:
        try:
            await callback.message.edit_text(texts.ALREADY_JOINED_MSG)
        except TelegramAPIError:
            pass
        await callback.answer()
        return

    count = await repo.count_participants(session, gid)
    await publisher.update_counter(bot, g, count)
    try:
        await callback.message.edit_text(texts.CAPTCHA_PASSED)
    except TelegramAPIError:
        pass
    await callback.answer(texts.JOINED)

    # авторозыгрыш по числу участников (общая логика с защитой от гонки)
    await maybe_autodraw(session, bot, scheduler, g)


# Регистрируется ПОСЛЕ on_answer: ловит нажатия на устаревшие кнопки капчи
# (после успеха/сброса состояния), чтобы кнопка не «висела» спиннером.
@router.callback_query(Cap.filter(F.action == "answer"))
async def on_answer_stale(callback: CallbackQuery) -> None:
    await callback.answer(texts.CAPTCHA_EXPIRED, show_alert=True)
