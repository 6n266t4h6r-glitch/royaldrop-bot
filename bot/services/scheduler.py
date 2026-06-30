"""Автоподведение итогов по дате окончания."""
from __future__ import annotations

import logging

from aiogram import Bot
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from sqlalchemy import select

from ..db.base import Session
from ..db.models import STATUS_PUBLISHED, Giveaway
from ..utils import to_utc_aware
from . import publisher
from .draw import run_draw

logger = logging.getLogger(__name__)


class DrawScheduler:
    def __init__(self, bot: Bot) -> None:
        self.bot = bot
        self.scheduler = AsyncIOScheduler(timezone="UTC")

    def start(self) -> None:
        self.scheduler.start()

    @staticmethod
    def _job_id(gid: int) -> str:
        return f"giveaway:{gid}"

    def schedule(self, giveaway: Giveaway) -> None:
        if giveaway.end_at is None or giveaway.status != STATUS_PUBLISHED:
            return
        self.scheduler.add_job(
            self._fire,
            trigger="date",
            run_date=to_utc_aware(giveaway.end_at),
            args=[giveaway.id],
            id=self._job_id(giveaway.id),
            replace_existing=True,
            # без лимита грейса: если бот лежал дольше часа после end_at,
            # просроченный розыгрыш всё равно подведётся при старте, а не отбросится
            misfire_grace_time=None,
        )
        logger.info("Запланирован розыгрыш %s на %s", giveaway.id, giveaway.end_at)

    def remove(self, gid: int) -> None:
        try:
            self.scheduler.remove_job(self._job_id(gid))
        except Exception:  # noqa: BLE001 — job могло и не быть
            pass

    async def _fire(self, gid: int) -> None:
        from ..db import repo

        try:
            async with Session() as session:
                giveaway = await repo.get_giveaway(session, gid)
                if not giveaway or giveaway.status != STATUS_PUBLISHED:
                    return
                # атомарный захват: если кто-то уже подвёл итоги — выходим
                if not await repo.try_claim_draw(session, gid):
                    return
                result = await run_draw(session, giveaway)
                await session.commit()
                await publisher.announce(self.bot, giveaway, result.winners)
            logger.info("Авторозыгрыш %s завершён", gid)
        except Exception:
            logger.exception("Ошибка авторозыгрыша %s", gid)

    async def load_pending(self) -> None:
        """При старте — планируем уже опубликованные розыгрыши с датой."""
        async with Session() as session:
            rows = (
                await session.scalars(
                    select(Giveaway).where(
                        Giveaway.status == STATUS_PUBLISHED,
                        Giveaway.end_at.isnot(None),
                    )
                )
            ).all()
            for g in rows:
                self.schedule(g)
