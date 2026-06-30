"""Ручное подведение итогов (случайный розыгрыш) и отмена."""
import html

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.types import CallbackQuery
from sqlalchemy.ext.asyncio import AsyncSession

from ... import texts
from ...callbacks import GA
from ...db import repo
from ...db.models import STATUS_CANCELLED, STATUS_PUBLISHED
from ...keyboards import manage_kb
from ...services import publisher
from ...services.draw import run_draw
from ...services.scheduler import DrawScheduler
from . import common

router = Router()


@router.callback_query(GA.filter(F.action == "draw"))
async def draw_confirm(callback: CallbackQuery, callback_data: GA, session: AsyncSession) -> None:
    g = await repo.get_giveaway(session, callback_data.gid)
    if not g or not common.can_manage(callback.from_user.id, g):
        await callback.answer("Розыгрыш не найден", show_alert=True)
        return
    if g.status != STATUS_PUBLISHED:
        await callback.answer("Розыгрыш не активен", show_alert=True)
        return
    count = await repo.count_participants(session, g.id)
    text = texts.DRAW_CONFIRM.format(
        title=html.escape(g.title), count=count, places=g.winners_count
    )
    await common.safe_edit(callback, text, manage_kb.draw_confirm_kb(g.id))
    await callback.answer()


@router.callback_query(GA.filter(F.action == "draw_yes"))
async def draw_yes(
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
    if g.status != STATUS_PUBLISHED:
        await callback.answer("Розыгрыш не активен", show_alert=True)
        return
    if await repo.count_participants(session, g.id) == 0:
        await callback.answer(texts.DRAW_NO_PARTICIPANTS, show_alert=True)
        return
    # атомарный захват: страхует от двойного подведения (таймер/по числу/вручную)
    if not await repo.try_claim_draw(session, g.id):
        await callback.answer("Розыгрыш уже завершён", show_alert=True)
        return

    result = await run_draw(session, g)
    await session.commit()
    await publisher.announce(bot, g, result.winners)
    scheduler.remove(g.id)

    note = texts.DRAW_DONE
    if result.empty_places:
        note += texts.DRAW_EMPTY_NOTE.format(places=", ".join(map(str, result.empty_places)))

    reloaded = await repo.get_giveaway(session, g.id)
    text, cnt = await common.render_card_text(session, reloaded)
    await common.safe_edit(callback, note + "\n\n" + text, manage_kb.card_kb(reloaded, cnt))
    await callback.answer(texts.DRAW_DONE)


@router.callback_query(GA.filter(F.action == "cancel"))
async def cancel_confirm(callback: CallbackQuery, callback_data: GA, session: AsyncSession) -> None:
    g = await repo.get_giveaway(session, callback_data.gid)
    if not g or not common.can_manage(callback.from_user.id, g):
        await callback.answer("Розыгрыш не найден", show_alert=True)
        return
    await common.safe_edit(
        callback,
        texts.CANCEL_CONFIRM.format(title=html.escape(g.title)),
        manage_kb.cancel_confirm_kb(g.id),
    )
    await callback.answer()


@router.callback_query(GA.filter(F.action == "cancel_yes"))
async def cancel_yes(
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
    g.status = STATUS_CANCELLED
    await session.flush()
    scheduler.remove(g.id)

    if g.channel and g.message_id:
        try:
            await bot.edit_message_reply_markup(
                chat_id=g.channel, message_id=g.message_id, reply_markup=None
            )
        except TelegramAPIError:
            pass

    reloaded = await repo.get_giveaway(session, g.id)
    text, cnt = await common.render_card_text(session, reloaded)
    await common.safe_edit(
        callback, texts.CANCELLED + "\n\n" + text, manage_kb.card_kb(reloaded, cnt)
    )
    await callback.answer(texts.CANCELLED)
