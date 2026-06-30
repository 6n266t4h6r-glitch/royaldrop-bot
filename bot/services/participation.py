"""Общая логика участия, переиспользуемая обычным участием, капчей и Mini App."""
import logging

from aiogram import Bot
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import repo
from ..db.models import Giveaway
from . import publisher
from .draw import run_draw

logger = logging.getLogger(__name__)


async def maybe_autodraw(
    session: AsyncSession, bot: Bot, scheduler, giveaway: Giveaway
) -> bool:
    """Если задан target_count и он достигнут — атомарно подводит итоги.

    Возвращает True, если розыгрыш был завершён этим вызовом. Вызывать после
    того, как участник уже добавлен и зафиксирован (commit)."""
    if not giveaway.target_count:
        return False
    count = await repo.count_participants(session, giveaway.id)
    if count < giveaway.target_count:
        return False
    if not await repo.try_claim_draw(session, giveaway.id):
        return False
    result = await run_draw(session, giveaway)
    await session.commit()
    await publisher.announce(bot, giveaway, result.winners)
    if scheduler is not None:
        scheduler.remove(giveaway.id)
    logger.info("Авторозыгрыш по числу участников: %s", giveaway.id)
    return True
