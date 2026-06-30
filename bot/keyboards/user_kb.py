from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from .. import runtime, texts
from ..callbacks import Cap, Join
from ..config import settings


def _participate_url(gid: int) -> str | None:
    if not runtime.bot_username:
        return None
    if settings.captcha_enabled:
        # боевая капча через Mini App (SmartCaptcha)
        if settings.webapp_short_name:
            # Direct Link Mini App (создан через /newapp с коротким именем)
            return (
                f"https://t.me/{runtime.bot_username}/{settings.webapp_short_name}"
                f"?startapp=ga_{gid}"
            )
        # основной Mini App бота (BotFather → Configure Mini App / кнопка Open App)
        return f"https://t.me/{runtime.bot_username}?startapp=ga_{gid}"
    # запасной вариант — математическая капча в боте
    return f"https://t.me/{runtime.bot_username}?start=ga_{gid}"


def participate_kb(gid: int, count: int, captcha: bool = False) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    label = f"Участвовать · {count}"
    url = _participate_url(gid) if captcha else None
    if url:
        builder.button(text=label, url=url)
    else:
        builder.button(text=label, callback_data=Join(action="join", gid=gid).pack())
    return builder.as_markup()


def subscribe_kb(channels, gid: int) -> InlineKeyboardMarkup:
    """Кнопки-ссылки на каналы + «Проверить подписку» (для участия без капчи)."""
    builder = InlineKeyboardBuilder()
    for ch in channels:
        if ch.url:
            title = ch.title or ch.ref
            builder.row(InlineKeyboardButton(text=f"➕ {title}", url=ch.url))
    builder.row(
        InlineKeyboardButton(
            text="✅ Проверить подписку",
            callback_data=Join(action="check", gid=gid).pack(),
        )
    )
    return builder.as_markup()


def cap_subscribe_kb(channels, gid: int) -> InlineKeyboardMarkup:
    """Подписка + «продолжить» внутри капча-сценария."""
    builder = InlineKeyboardBuilder()
    for ch in channels:
        if ch.url:
            title = ch.title or ch.ref
            builder.row(InlineKeyboardButton(text=f"➕ {title}", url=ch.url))
    builder.row(
        InlineKeyboardButton(
            text=texts.CAPTCHA_SUB_BUTTON,
            callback_data=Cap(action="sub", gid=gid).pack(),
        )
    )
    return builder.as_markup()


def cap_answers_kb(gid: int, options: list[int]) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for o in options:
        builder.button(text=str(o), callback_data=Cap(action="answer", gid=gid, value=o).pack())
    builder.adjust(2)
    return builder.as_markup()
