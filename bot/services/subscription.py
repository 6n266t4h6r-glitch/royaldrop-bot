"""Проверка обязательной подписки на каналы."""
import logging

from aiogram import Bot
from aiogram.enums import ChatMemberStatus
from aiogram.exceptions import TelegramAPIError

logger = logging.getLogger(__name__)

_OK_STATUSES = {
    ChatMemberStatus.CREATOR,
    ChatMemberStatus.ADMINISTRATOR,
    ChatMemberStatus.MEMBER,
}


async def is_member(bot: Bot, chat_ref: str, user_id: int) -> bool:
    """True, если пользователь подписан. При невозможности проверить — True
    (не блокируем участие из-за того, что бот не админ канала)."""
    try:
        member = await bot.get_chat_member(chat_id=chat_ref, user_id=user_id)
    except TelegramAPIError as e:
        logger.warning("Не удалось проверить подписку %s в %s: %s", user_id, chat_ref, e)
        return True
    if member.status in _OK_STATUSES:
        return True
    # ChatMemberRestricted: всё ещё участник, но с ограничениями
    if member.status == ChatMemberStatus.RESTRICTED:
        return bool(getattr(member, "is_member", False))
    return False


async def missing_subscriptions(bot: Bot, user_id: int, channels) -> list:
    """Возвращает список каналов, на которые пользователь НЕ подписан."""
    missing = []
    for ch in channels:
        if not await is_member(bot, ch.ref, user_id):
            missing.append(ch)
    return missing
