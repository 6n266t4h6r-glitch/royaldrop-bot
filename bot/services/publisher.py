"""Публикация поста в канал, счётчик участников и публикация итогов."""
from __future__ import annotations

import html
import logging
import time

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError, TelegramRetryAfter

from ..db.models import Giveaway, Winner
from ..keyboards.user_kb import participate_kb
from ..utils import plural_places, to_local_str

logger = logging.getLogger(__name__)

_MEDALS = {1: "🥇", 2: "🥈", 3: "🥉"}
MAX_MSG = 4096  # лимит длины сообщения Telegram
MAX_CAPTION = 1024  # лимит подписи к фото
PRIZE_CAP = 200  # сколько символов приза показываем в строке победителя
COUNTER_THROTTLE = 2.0  # не чаще раза в N секунд правим счётчик одного поста

FINISHED_CAPTION = "Розыгрыш завершён. Итоги опубликованы ниже."

# время последней правки счётчика по каждому розыгрышу (анти-флуд)
_last_counter: dict[int, float] = {}


def _esc(text: str | None) -> str:
    return html.escape(text or "")


def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _chunks(text: str, limit: int) -> list[str]:
    """Режет текст на куски <= limit, по возможности по границам строк."""
    out: list[str] = []
    buf = ""
    for line in text.split("\n"):
        while len(line) > limit:
            out.append(line[:limit])
            line = line[limit:]
        if buf and len(buf) + len(line) + 1 > limit:
            out.append(buf)
            buf = line
        else:
            buf = line if not buf else f"{buf}\n{line}"
    if buf:
        out.append(buf)
    return out or [""]


async def _send_long(bot: Bot, chat: str, text: str) -> None:
    for chunk in _chunks(text, MAX_MSG):
        try:
            await bot.send_message(chat_id=chat, text=chunk)
        except TelegramAPIError as e:
            logger.warning("Не отправил итоги в %s: %s", chat, e)


def _prize_lines(places) -> list[str]:
    """Строки призов; если у всех мест приз одинаковый — кратко «N мест — приз»."""
    places = sorted(places, key=lambda p: p.place_number)
    prizes = [p.prize or "" for p in places]
    n = len(places)
    if n > 1 and prizes[0] and all(p == prizes[0] for p in prizes):
        return [f"🏆 {n} {plural_places(n)} — {_esc(_clip(prizes[0], PRIZE_CAP))}"]
    out = []
    for p in places:
        medal = _MEDALS.get(p.place_number, f"{p.place_number}.")
        prize = _esc(_clip(p.prize, PRIZE_CAP)) if p.prize else "приз"
        out.append(f"{medal} {prize}")
    return out


def render_post(giveaway: Giveaway, count: int) -> str:
    # свой текст поста — публикуем как есть (это уже валидный HTML из message.html_text)
    if giveaway.custom_text:
        return giveaway.custom_text

    lines = [f"<b>{_esc(giveaway.title)}</b>"]
    if giveaway.description:
        lines.append("")
        lines.append(_esc(giveaway.description))

    if giveaway.places:
        lines.append("")
        lines.append("<b>Призовые места:</b>")
        lines += _prize_lines(giveaway.places)

    if giveaway.required_channels:
        chans = ", ".join(
            (f"@{c.ref.lstrip('@')}" if c.ref.startswith("@") else (c.title or c.ref))
            for c in giveaway.required_channels
        )
        lines.append("")
        lines.append(f"<b>Условие участия:</b> подписка на {chans}")

    lines.append("")
    if giveaway.end_at:
        lines.append(f"<b>Подведение итогов:</b> {to_local_str(giveaway.end_at)}")
    elif giveaway.target_count:
        lines.append(
            f"<b>Подведение итогов:</b> при достижении {giveaway.target_count} участников"
        )
    else:
        lines.append("<b>Подведение итогов:</b> по решению организатора")

    lines.append("")
    lines.append("Чтобы принять участие, нажмите кнопку ниже.")
    return "\n".join(lines)


def _winner_line(w: Winner) -> str:
    medal = _MEDALS.get(w.place_number, f"{w.place_number}.")
    name = w.display_name or "—"
    if w.user_id:
        who = f'<a href="tg://user?id={w.user_id}">{_esc(name)}</a>'
    elif w.username:
        who = f"@{_esc(w.username)}"
    else:
        who = _esc(name)
    tail = f" — {_esc(_clip(w.prize, PRIZE_CAP))}" if w.prize else ""
    return f"{medal} {who}{tail}"


def render_results(giveaway: Giveaway, winners: list[Winner]) -> str:
    lines = [f"<b>{_esc(giveaway.title)}</b> — розыгрыш завершён.", ""]
    if winners:
        lines.append("<b>Победители:</b>")
        for w in sorted(winners, key=lambda x: x.place_number):
            lines.append(_winner_line(w))
    else:
        lines.append("Участников не было.")
    lines.append("")
    lines.append("Поздравляем победителей!")
    return "\n".join(lines)


def render_winner_dm(giveaway: Giveaway, w: Winner) -> str:
    prize = f"\nВаш приз: <b>{_esc(w.prize)}</b>" if w.prize else ""
    return (
        f"Поздравляем! Вы заняли <b>{w.place_number}-е место</b> "
        f"в розыгрыше «{_esc(giveaway.title)}».{prize}\n\n"
        "Организатор свяжется с вами для уточнения деталей."
    )


async def publish(bot: Bot, giveaway: Giveaway, target: str) -> int:
    """Публикует пост в канал, возвращает message_id."""
    text = render_post(giveaway, 0)
    kb = participate_kb(giveaway.id, 0, giveaway.captcha)
    if giveaway.photo_file_id:
        msg = await bot.send_photo(
            chat_id=target, photo=giveaway.photo_file_id, caption=text, reply_markup=kb
        )
    else:
        msg = await bot.send_message(chat_id=target, text=text, reply_markup=kb)
    return msg.message_id


async def update_counter(bot: Bot, giveaway: Giveaway, count: int) -> None:
    if not (giveaway.channel and giveaway.message_id):
        return
    # анти-флуд: Telegram жёстко лимитирует частоту правок одного сообщения
    now = time.monotonic()
    if now - _last_counter.get(giveaway.id, 0.0) < COUNTER_THROTTLE:
        return
    _last_counter[giveaway.id] = now
    try:
        await bot.edit_message_reply_markup(
            chat_id=giveaway.channel,
            message_id=giveaway.message_id,
            reply_markup=participate_kb(giveaway.id, count, giveaway.captcha),
        )
    except TelegramRetryAfter as e:
        logger.warning("Счётчик %s: flood control, retry_after=%s", giveaway.id, e.retry_after)
    except TelegramAPIError as e:
        logger.debug("Не обновил счётчик для %s: %s", giveaway.id, e)


async def announce(bot: Bot, giveaway: Giveaway, winners: list[Winner]) -> None:
    text = render_results(giveaway, winners)

    # 1. Гасим кнопку под исходным постом и помечаем завершение.
    #    У фото подпись ограничена 1024 символами, поэтому туда — короткая пометка,
    #    а полные итоги уходят отдельным сообщением (шаг 2).
    if giveaway.channel and giveaway.message_id:
        try:
            if giveaway.photo_file_id:
                await bot.edit_message_caption(
                    chat_id=giveaway.channel,
                    message_id=giveaway.message_id,
                    caption=FINISHED_CAPTION,
                    reply_markup=None,
                )
            else:
                await bot.edit_message_text(
                    text=_clip(text, MAX_MSG),
                    chat_id=giveaway.channel,
                    message_id=giveaway.message_id,
                    reply_markup=None,
                )
        except TelegramAPIError as e:
            logger.warning("Не отредактировал пост %s: %s", giveaway.id, e)
            # хотя бы уберём кнопку
            try:
                await bot.edit_message_reply_markup(
                    chat_id=giveaway.channel,
                    message_id=giveaway.message_id,
                    reply_markup=None,
                )
            except TelegramAPIError:
                pass

    # 2. Отдельный пост с итогами в канал (с разбивкой по лимиту длины)
    if giveaway.channel:
        await _send_long(bot, giveaway.channel, text)

    # 3. Личные поздравления тем, кто запускал бота
    for w in winners:
        if not w.user_id:
            continue
        try:
            await bot.send_message(chat_id=w.user_id, text=render_winner_dm(giveaway, w))
        except TelegramAPIError as e:
            logger.debug("Не написал победителю %s: %s", w.user_id, e)
