"""Общие хелперы управления розыгрышем: рендер карточки и безопасное редактирование."""
from __future__ import annotations

import html
import logging

from aiogram.exceptions import TelegramBadRequest
from aiogram.types import CallbackQuery
from sqlalchemy.ext.asyncio import AsyncSession

from ...db import repo
from ...db.models import Giveaway
from ...keyboards import manage_kb
from ...utils import to_local_str

logger = logging.getLogger(__name__)


def esc(text: str | None) -> str:
    return html.escape(text or "")


def can_manage(user_id: int, g: Giveaway) -> bool:
    """Управлять розыгрышем может только его создатель."""
    return g.created_by == user_id


async def render_card_text(session: AsyncSession, g: Giveaway) -> tuple[str, int]:
    count = await repo.count_participants(session, g.id)
    lines = [
        f"<b>{esc(g.title)}</b>",
        f"Статус: {manage_kb.status_label(g.status)}",
    ]
    if g.custom_text:
        lines += ["", "Текст поста: свой"]
    elif g.description:
        lines += ["", esc(g.description)]
    lines += [
        "",
        f"👥 Участников: <b>{count}</b>",
        f"🏆 Призовых мест: <b>{g.winners_count}</b>",
    ]
    for p in sorted(g.places, key=lambda x: x.place_number):
        lines.append(f"  {p.place_number}. {esc(p.prize) if p.prize else '—'}")

    if g.required_channels:
        chans = ", ".join(
            (c.ref if c.ref.startswith("@") else (c.title or c.ref))
            for c in g.required_channels
        )
        lines += ["", f"Подписка: {esc(chans)}"]

    conds = []
    if g.end_at:
        conds.append(f"по дате {to_local_str(g.end_at)}")
    if g.target_count:
        conds.append(f"при {g.target_count} участниках")
    conds.append("вручную")
    lines += ["", "⏰ Итоги: " + ", ".join(conds)]

    if g.channel:
        lines.append(f"📣 Канал: {esc(g.channel)}")
    lines.append(f"🛡 Защита от ботов: {'включена' if g.captcha else 'выключена'}")

    if g.winners:
        lines += ["", "🏆 <b>Победители:</b>"]
        for w in sorted(g.winners, key=lambda x: x.place_number):
            who = w.display_name or (f"@{w.username}" if w.username else f"ID {w.user_id}")
            lines.append(f"  {w.place_number}. {esc(who)}")

    return "\n".join(lines), count


async def safe_edit(callback: CallbackQuery, text: str, reply_markup=None) -> None:
    """Редактирует сообщение; если нельзя (фото/без текста/идентично) — шлёт новое."""
    try:
        await callback.message.edit_text(text, reply_markup=reply_markup)
    except TelegramBadRequest as e:
        if "not modified" in str(e).lower():
            return
        try:
            await callback.message.answer(text, reply_markup=reply_markup)
        except TelegramBadRequest as e2:
            logger.warning("safe_edit fallback failed: %s", e2)


async def show_card(callback: CallbackQuery, session: AsyncSession, g: Giveaway) -> None:
    text, count = await render_card_text(session, g)
    await safe_edit(callback, text, manage_kb.card_kb(g, count))
