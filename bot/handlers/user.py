"""Пользовательская часть: /start и участие по кнопке под постом."""
import logging

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.types import CallbackQuery
from sqlalchemy.ext.asyncio import AsyncSession

from .. import texts
from ..callbacks import Join
from ..db import repo
from ..db.models import STATUS_PUBLISHED
from ..keyboards.user_kb import subscribe_kb
from ..services import publisher
from ..services.participation import maybe_autodraw
from ..services.scheduler import DrawScheduler
from ..services.subscription import missing_subscriptions

logger = logging.getLogger(__name__)
router = Router()


def _channels_alert(channels) -> str:
    lines = [texts.NOT_SUBSCRIBED, ""]
    for ch in channels:
        if ch.ref.startswith("@"):
            lines.append(ch.ref)
        elif ch.url:
            lines.append(ch.url)
        else:
            lines.append(ch.title or ch.ref)
    return "\n".join(lines)


@router.callback_query(Join.filter(F.action.in_({"join", "check"})))
async def on_join(
    callback: CallbackQuery,
    callback_data: Join,
    session: AsyncSession,
    bot: Bot,
    scheduler: DrawScheduler,
) -> None:
    giveaway = await repo.get_giveaway(session, callback_data.gid)
    if giveaway is None or giveaway.status != STATUS_PUBLISHED:
        await callback.answer(texts.GIVEAWAY_NOT_ACTIVE, show_alert=True)
        return

    # защищённый розыгрыш: участие только через капчу (deep-link), не через callback
    if giveaway.captcha:
        await callback.answer(texts.CAPTCHA_USE_BUTTON, show_alert=True)
        return

    await repo.upsert_user(session, callback.from_user)

    # Проверка обязательной подписки
    if giveaway.required_channels:
        missing = await missing_subscriptions(bot, callback.from_user.id, giveaway.required_channels)
        if missing:
            await callback.answer(_channels_alert(missing), show_alert=True)
            # дополнительно попробуем прислать кнопки в личку (если бот запущен)
            try:
                await bot.send_message(
                    callback.from_user.id,
                    texts.NOT_SUBSCRIBED,
                    reply_markup=subscribe_kb(missing, giveaway.id),
                )
            except TelegramAPIError:
                pass
            return

    added = await repo.add_participant(session, giveaway.id, callback.from_user.id)
    if not added:
        await callback.answer(texts.ALREADY_JOINED)
        return

    count = await repo.count_participants(session, giveaway.id)
    await publisher.update_counter(bot, giveaway, count)
    await callback.answer(texts.JOINED)

    # Авторозыгрыш по числу участников (общая логика с защитой от гонки)
    await maybe_autodraw(session, bot, scheduler, giveaway)
