from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from ..callbacks import GA
from ..db.models import (
    STATUS_CANCELLED,
    STATUS_DRAFT,
    STATUS_FINISHED,
    STATUS_PUBLISHED,
    Giveaway,
)

PARTICIPANTS_PAGE = 10

_STATUS_LABEL = {
    STATUS_DRAFT: "📝 черновик",
    STATUS_PUBLISHED: "🟢 идёт",
    STATUS_FINISHED: "🏁 завершён",
    STATUS_CANCELLED: "❌ отменён",
}


def status_label(status: str) -> str:
    return _STATUS_LABEL.get(status, status)


def main_menu() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="➕ Создать розыгрыш", callback_data=GA(action="create", gid=0).pack())
    builder.button(text="📋 Мои розыгрыши", callback_data=GA(action="list", gid=0).pack())
    builder.adjust(1)
    return builder.as_markup()


def giveaways_list_kb(items: list[Giveaway]) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for g in items:
        builder.row(
            InlineKeyboardButton(
                text=f"{status_label(g.status)} · {g.title}",
                callback_data=GA(action="card", gid=g.id).pack(),
            )
        )
    builder.row(
        InlineKeyboardButton(text="⬅️ В меню", callback_data=GA(action="menu", gid=0).pack())
    )
    return builder.as_markup()


def card_kb(giveaway: Giveaway, count: int) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    gid = giveaway.id
    status = giveaway.status

    if status == STATUS_DRAFT:
        builder.row(
            InlineKeyboardButton(
                text="🚀 Опубликовать", callback_data=GA(action="pubnow", gid=gid).pack()
            )
        )
    builder.row(
        InlineKeyboardButton(
            text=f"👥 Участники ({count})",
            callback_data=GA(action="participants", gid=gid, page=0).pack(),
        )
    )
    if status == STATUS_PUBLISHED:
        builder.row(
            InlineKeyboardButton(
                text="🏆 Подвести итоги", callback_data=GA(action="draw", gid=gid).pack()
            )
        )
    if status in (STATUS_DRAFT, STATUS_PUBLISHED):
        builder.row(
            InlineKeyboardButton(
                text="❌ Отменить", callback_data=GA(action="cancel", gid=gid).pack()
            )
        )
    builder.row(
        InlineKeyboardButton(text="⬅️ К списку", callback_data=GA(action="list", gid=0).pack())
    )
    return builder.as_markup()


def _pager(builder: InlineKeyboardBuilder, cb_factory, page: int, total: int, page_size: int):
    row = []
    if page > 0:
        row.append(InlineKeyboardButton(text="◀️", callback_data=cb_factory(page - 1)))
    if (page + 1) * page_size < total:
        row.append(InlineKeyboardButton(text="▶️", callback_data=cb_factory(page + 1)))
    if row:
        builder.row(*row)


def participants_view_kb(gid: int, page: int, total: int) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    _pager(
        builder,
        lambda p: GA(action="participants", gid=gid, page=p).pack(),
        page,
        total,
        PARTICIPANTS_PAGE,
    )
    builder.row(
        InlineKeyboardButton(text="⬅️ К розыгрышу", callback_data=GA(action="card", gid=gid).pack())
    )
    return builder.as_markup()


def draw_confirm_kb(gid: int) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="✅ Да, подвести итоги", callback_data=GA(action="draw_yes", gid=gid).pack())
    builder.button(text="⬅️ Назад", callback_data=GA(action="card", gid=gid).pack())
    builder.adjust(1)
    return builder.as_markup()


def cancel_confirm_kb(gid: int) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="❌ Да, отменить", callback_data=GA(action="cancel_yes", gid=gid).pack())
    builder.button(text="⬅️ Назад", callback_data=GA(action="card", gid=gid).pack())
    builder.adjust(1)
    return builder.as_markup()


def confirm_create_kb(captcha: bool) -> InlineKeyboardMarkup:
    """Финальный шаг создания (gid ещё нет — простые callback-строки)."""
    builder = InlineKeyboardBuilder()
    builder.button(
        text=f"🛡 Защита от ботов: {'включена' if captcha else 'выключена'}",
        callback_data="create:toggle_captcha",
    )
    builder.button(text="🚀 Опубликовать сейчас", callback_data="create:publish")
    builder.button(text="💾 Сохранить черновиком", callback_data="create:draft")
    builder.button(text="❌ Отменить создание", callback_data="create:cancel")
    builder.adjust(1)
    return builder.as_markup()
