"""Создание розыгрыша (FSM) и публикация в канал."""
from __future__ import annotations

import html
import logging
from datetime import datetime

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from ... import texts
from ...callbacks import GA
from ...db import repo
from ...db.models import (
    STATUS_DRAFT,
    STATUS_PUBLISHED,
    Giveaway,
    Place,
    RequiredChannel,
)
from ...keyboards import manage_kb
from ...services import publisher
from ...services.scheduler import DrawScheduler
from ...states import CreateGiveaway
from ...utils import to_local_str
from . import common

logger = logging.getLogger(__name__)
# Создание розыгрыша доступно любому пользователю (не только админам).
router = Router()

MAX_PLACES = 50


def _esc(text: str | None) -> str:
    return html.escape(text or "")


# ---------- Парсинг каналов ----------
def _chat_to_channel(chat) -> dict:
    if chat.username:
        return {
            "ref": f"@{chat.username}",
            "title": chat.title,
            "url": f"https://t.me/{chat.username}",
        }
    return {"ref": str(chat.id), "title": chat.title, "url": None}


def _parse_channel_tokens(text: str) -> list[dict]:
    result: list[dict] = []
    for raw in text.replace(",", " ").split():
        tok = raw.strip()
        if not tok:
            continue
        if tok.startswith("@"):
            uname = tok.lstrip("@")
            result.append({"ref": f"@{uname}", "title": f"@{uname}", "url": f"https://t.me/{uname}"})
        elif "t.me/" in tok:
            uname = tok.rsplit("/", 1)[-1]
            if uname.startswith("+") or not uname:
                continue  # приватная ссылка — подписку проверить нельзя
            result.append({"ref": f"@{uname}", "title": f"@{uname}", "url": f"https://t.me/{uname}"})
        elif tok.lstrip("-").isdigit():
            result.append({"ref": tok, "title": None, "url": None})
    return result


# ---------- Старт ----------
@router.callback_query(GA.filter(F.action == "create"))
async def create_start(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await state.set_state(CreateGiveaway.title)
    await common.safe_edit(callback, texts.ASK_TITLE)
    await callback.answer()


_YES = {"да", "д", "yes", "y", "ага", "+", "1"}


@router.message(CreateGiveaway.title)
async def step_title(message: Message, state: FSMContext) -> None:
    title = (message.text or "").strip()
    if not title:
        await message.answer("Введите название текстом.")
        return
    await state.update_data(title=title)
    await state.set_state(CreateGiveaway.post_mode)
    await message.answer(texts.ASK_POST_MODE)


@router.message(CreateGiveaway.post_mode)
async def step_post_mode(message: Message, state: FSMContext) -> None:
    if (message.text or "").strip() == "-":
        await state.update_data(custom_text=None)
        await state.set_state(CreateGiveaway.description)
        await message.answer(texts.ASK_DESCRIPTION)
    else:
        await state.set_state(CreateGiveaway.custom_text)
        await message.answer(texts.ASK_CUSTOM_TEXT)


@router.message(CreateGiveaway.custom_text)
async def step_custom_text(message: Message, state: FSMContext) -> None:
    if not message.text:
        await message.answer(texts.ASK_CUSTOM_TEXT)
        return
    # html_text сохраняет форматирование пользователя как валидный HTML
    await state.update_data(custom_text=message.html_text, description="")
    await state.set_state(CreateGiveaway.photo)
    await message.answer(texts.ASK_PHOTO)


@router.message(CreateGiveaway.description)
async def step_description(message: Message, state: FSMContext) -> None:
    text = (message.text or "").strip()
    await state.update_data(description="" if text == "-" else text)
    await state.set_state(CreateGiveaway.photo)
    await message.answer(texts.ASK_PHOTO)


@router.message(CreateGiveaway.photo)
async def step_photo(message: Message, state: FSMContext) -> None:
    if message.photo:
        await state.update_data(photo=message.photo[-1].file_id)
    elif message.text and message.text.strip() == "-":
        await state.update_data(photo=None)
    else:
        await message.answer(texts.ASK_PHOTO)
        return
    await state.set_state(CreateGiveaway.winners)
    await message.answer(texts.ASK_WINNERS)


@router.message(CreateGiveaway.winners)
async def step_winners(message: Message, state: FSMContext) -> None:
    raw = (message.text or "").strip()
    if not raw.isdigit():
        await message.answer(texts.BAD_NUMBER)
        return
    n = int(raw)
    if not 1 <= n <= MAX_PLACES:
        await message.answer(f"⚠️ Допустимо от 1 до {MAX_PLACES} мест.")
        return
    await state.update_data(winners=n, prizes=[], cur=1)
    if n == 1:
        await state.set_state(CreateGiveaway.prize_all)
        await message.answer(texts.ASK_PRIZE_ALL.format(n=n))
    else:
        await state.set_state(CreateGiveaway.prize_mode)
        await message.answer(texts.ASK_PRIZE_MODE.format(n=n))


@router.message(CreateGiveaway.prize_mode)
async def step_prize_mode(message: Message, state: FSMContext) -> None:
    n = (await state.get_data()).get("winners", 1)
    if (message.text or "").strip().lower() in _YES:
        await state.set_state(CreateGiveaway.prize_all)
        await message.answer(texts.ASK_PRIZE_ALL.format(n=n))
    else:
        await state.update_data(prizes=[], cur=1)
        await state.set_state(CreateGiveaway.prize)
        await message.answer(texts.ASK_PRIZE.format(place=1))


@router.message(CreateGiveaway.prize_all)
async def step_prize_all(message: Message, state: FSMContext) -> None:
    n = (await state.get_data()).get("winners", 1)
    text = (message.text or "").strip()
    await state.update_data(prizes=[("" if text == "-" else text)] * n)
    await state.set_state(CreateGiveaway.channels)
    await message.answer(texts.ASK_CHANNELS)


@router.message(CreateGiveaway.prize)
async def step_prize(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    prizes = list(data.get("prizes", []))
    cur = data.get("cur", 1)
    total = data.get("winners", 1)

    text = (message.text or "").strip()
    prizes.append("" if text == "-" else text)
    cur += 1
    await state.update_data(prizes=prizes, cur=cur)

    if cur <= total:
        await message.answer(texts.ASK_PRIZE.format(place=cur))
        return
    await state.set_state(CreateGiveaway.channels)
    await message.answer(texts.ASK_CHANNELS)


@router.message(CreateGiveaway.channels)
async def step_channels(message: Message, state: FSMContext) -> None:
    text = (message.text or "").strip()
    if message.forward_from_chat:
        channels = [_chat_to_channel(message.forward_from_chat)]
    elif getattr(message, "forward_origin", None) is not None:
        # это форвард, но не из канала (от пользователя/скрытого аккаунта) —
        # иначе бы распарсили @-упоминания из текста самого поста
        await message.answer(texts.BAD_FORWARD)
        return
    elif text == "-":
        channels = []
    else:
        channels = _parse_channel_tokens(text)
        if not channels:
            await message.answer(texts.BAD_CHANNEL)
            return
    await state.update_data(channels=channels)
    await state.set_state(CreateGiveaway.end_at)
    await message.answer(texts.ASK_END_AT)


@router.message(CreateGiveaway.end_at)
async def step_end_at(message: Message, state: FSMContext) -> None:
    from ...utils import parse_local_dt, utcnow

    text = (message.text or "").strip()
    if text == "-":
        await state.update_data(end_at=None)
    else:
        dt = parse_local_dt(text)
        if dt is None:
            await message.answer(texts.BAD_DATE)
            return
        if dt <= utcnow():
            await message.answer(texts.BAD_DATE_PAST)
            return
        await state.update_data(end_at=dt.isoformat())
    await state.set_state(CreateGiveaway.target_count)
    await message.answer(texts.ASK_TARGET_COUNT)


@router.message(CreateGiveaway.target_count)
async def step_target(message: Message, state: FSMContext) -> None:
    text = (message.text or "").strip()
    if text == "-":
        await state.update_data(target_count=None)
    elif text.isdigit() and int(text) > 0:
        await state.update_data(target_count=int(text))
    else:
        await message.answer(texts.BAD_NUMBER)
        return
    await state.set_state(CreateGiveaway.publish_channel)
    await message.answer(texts.ASK_PUBLISH_CHANNEL)


@router.message(CreateGiveaway.publish_channel)
async def step_publish_channel(message: Message, state: FSMContext) -> None:
    if message.forward_from_chat:
        ch = _chat_to_channel(message.forward_from_chat)
    elif getattr(message, "forward_origin", None) is not None:
        await message.answer(texts.BAD_FORWARD)
        return
    else:
        toks = _parse_channel_tokens((message.text or "").strip())
        ch = toks[0] if toks else None
    if not ch:
        await message.answer(texts.BAD_CHANNEL)
        return
    await state.update_data(publish=ch)
    await state.set_state(CreateGiveaway.confirm)
    captcha = (await state.get_data()).get("captcha", True)
    await message.answer(
        await _build_summary(state), reply_markup=manage_kb.confirm_create_kb(captcha)
    )


async def _build_summary(state: FSMContext) -> str:
    data = await state.get_data()
    lines = ["<b>Проверьте розыгрыш перед публикацией</b>", ""]
    lines.append(f"<b>Название:</b> {_esc(data['title'])}")
    if data.get("custom_text"):
        lines.append("<b>Текст поста:</b> свой")
    elif data.get("description"):
        lines.append(f"<b>Описание:</b> {_esc(data['description'])}")
    lines.append(f"<b>Фото:</b> {'есть' if data.get('photo') else 'нет'}")
    lines.append(f"<b>Призовых мест:</b> {data['winners']}")
    prizes = data.get("prizes", [])
    if len(prizes) > 1 and prizes[0] and all(p == prizes[0] for p in prizes):
        lines.append(f"  все {len(prizes)} — {_esc(prizes[0])}")
    else:
        for i, prize in enumerate(prizes, start=1):
            lines.append(f"  {i}. {_esc(prize) if prize else '—'}")
    chans = data.get("channels", [])
    lines.append(
        "<b>Подписка:</b> "
        + (", ".join(_esc(c["ref"]) for c in chans) if chans else "не требуется")
    )
    end_at = data.get("end_at")
    lines.append(
        "<b>Окончание:</b> "
        + (to_local_str(datetime.fromisoformat(end_at)) if end_at else "—")
    )
    lines.append(
        "<b>По числу участников:</b> "
        + (str(data["target_count"]) if data.get("target_count") else "—")
    )
    lines.append(
        "<b>Защита от ботов:</b> "
        + ("включена" if data.get("captcha", True) else "выключена")
    )
    lines.append(f"<b>Канал публикации:</b> {_esc(data['publish']['ref'])}")
    return "\n".join(lines)


async def _persist_giveaway(session: AsyncSession, admin_id: int, data: dict) -> Giveaway:
    end_at = data.get("end_at")
    g = Giveaway(
        title=data["title"],
        description=data.get("description", ""),
        custom_text=data.get("custom_text"),
        photo_file_id=data.get("photo"),
        winners_count=data["winners"],
        end_at=datetime.fromisoformat(end_at) if end_at else None,
        target_count=data.get("target_count"),
        captcha=data.get("captcha", True),
        channel=data["publish"]["ref"],
        created_by=admin_id,
        status=STATUS_DRAFT,
    )
    for i, prize in enumerate(data.get("prizes", []), start=1):
        g.places.append(Place(place_number=i, prize=prize))
    for ch in data.get("channels", []):
        g.required_channels.append(
            RequiredChannel(ref=ch["ref"], title=ch.get("title"), url=ch.get("url"))
        )
    session.add(g)
    await session.flush()
    return g


# ---------- Завершение создания ----------
@router.callback_query(CreateGiveaway.confirm, F.data == "create:toggle_captcha")
async def create_toggle_captcha(callback: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    new_value = not data.get("captcha", True)
    await state.update_data(captcha=new_value)
    await common.safe_edit(
        callback, await _build_summary(state), manage_kb.confirm_create_kb(new_value)
    )
    await callback.answer()


@router.callback_query(CreateGiveaway.confirm, F.data == "create:cancel")
async def create_cancel(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await common.safe_edit(callback, "❌ Создание отменено.", manage_kb.main_menu())
    await callback.answer()


@router.callback_query(CreateGiveaway.confirm, F.data.in_({"create:publish", "create:draft"}))
async def create_finish(
    callback: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
    bot: Bot,
    scheduler: DrawScheduler,
) -> None:
    data = await state.get_data()
    g = await _persist_giveaway(session, callback.from_user.id, data)
    publish_now = callback.data == "create:publish"
    note = texts.DRAFT_SAVED

    if publish_now:
        try:
            message_id = await publisher.publish(bot, g, g.channel)
        except TelegramAPIError as e:
            logger.warning("Публикация не удалась (gid=%s, channel=%s): %s", g.id, g.channel, e)
            await session.flush()  # сохранится как черновик
            await state.clear()
            reloaded = await repo.get_giveaway(session, g.id)
            text, count = await common.render_card_text(session, reloaded)
            await common.safe_edit(
                callback,
                texts.PUBLISH_FAIL + "\n\n" + text,
                manage_kb.card_kb(reloaded, count),
            )
            await callback.answer()
            return
        g.message_id = message_id
        g.status = STATUS_PUBLISHED
        # коммитим ДО планирования: джоб _fire открывает свою сессию и должен
        # увидеть published (важно для близких/прошедших дат)
        await session.commit()
        scheduler.schedule(g)
        note = texts.PUBLISHED_OK

    await state.clear()
    reloaded = await repo.get_giveaway(session, g.id)
    text, count = await common.render_card_text(session, reloaded)
    await common.safe_edit(callback, note + "\n\n" + text, manage_kb.card_kb(reloaded, count))
    await callback.answer()


# ---------- Публикация существующего черновика ----------
@router.callback_query(GA.filter(F.action == "pubnow"))
async def on_pubnow(
    callback: CallbackQuery,
    callback_data: GA,
    session: AsyncSession,
    bot: Bot,
    scheduler: DrawScheduler,
) -> None:
    g = await repo.get_giveaway(session, callback_data.gid)
    if not g or not common.can_manage(callback.from_user.id, g):
        await callback.answer("Розыгрыш не найден", show_alert=True)
        return
    if g.status != STATUS_DRAFT:
        await callback.answer("Нельзя опубликовать этот розыгрыш", show_alert=True)
        return
    if not g.channel:
        await callback.answer("Не задан канал публикации", show_alert=True)
        return
    try:
        message_id = await publisher.publish(bot, g, g.channel)
    except TelegramAPIError as e:
        logger.warning("Публикация не удалась (gid=%s, channel=%s): %s", g.id, g.channel, e)
        await callback.answer("Ошибка публикации", show_alert=True)
        await callback.message.answer(texts.PUBLISH_FAIL)
        return
    g.message_id = message_id
    g.status = STATUS_PUBLISHED
    await session.commit()  # см. коммент в create_finish: джоб читает в своей сессии
    scheduler.schedule(g)
    reloaded = await repo.get_giveaway(session, g.id)
    text, count = await common.render_card_text(session, reloaded)
    await common.safe_edit(
        callback, texts.PUBLISHED_OK + "\n\n" + text, manage_kb.card_kb(reloaded, count)
    )
    await callback.answer(texts.PUBLISHED_OK)
