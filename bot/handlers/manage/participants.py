"""Просмотр участников розыгрыша (с пагинацией)."""
import html

from aiogram import F, Router
from aiogram.types import CallbackQuery
from sqlalchemy.ext.asyncio import AsyncSession

from ...callbacks import GA
from ...db import repo
from ...keyboards import manage_kb
from . import common

router = Router()


@router.callback_query(GA.filter(F.action == "participants"))
async def on_participants(
    callback: CallbackQuery, callback_data: GA, session: AsyncSession
) -> None:
    g = await repo.get_giveaway(session, callback_data.gid)
    if not g or not common.can_manage(callback.from_user.id, g):
        await callback.answer("Розыгрыш не найден", show_alert=True)
        return

    page = max(callback_data.page, 0)
    page_size = manage_kb.PARTICIPANTS_PAGE
    total = await repo.count_participants(session, g.id)
    rows = await repo.list_participants(session, g.id, page_size, page * page_size)

    lines = [f"👥 <b>Участники</b> — «{html.escape(g.title)}»  (всего {total})", ""]
    if not rows:
        lines.append("Пока пусто.")
    else:
        start = page * page_size
        for i, (participant, user) in enumerate(rows, start=start + 1):
            if user and user.username:
                who = f"@{user.username}"
            elif user and user.full_name:
                who = html.escape(user.full_name)
            else:
                who = f"ID {participant.user_id}"
            lines.append(f"{i}. {who}")

    await common.safe_edit(
        callback, "\n".join(lines), manage_kb.participants_view_kb(g.id, page, total)
    )
    await callback.answer()
