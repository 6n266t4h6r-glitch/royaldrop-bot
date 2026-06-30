"""Случайный розыгрыш победителей — без какой-либо предопределённости."""
from __future__ import annotations

import random
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import STATUS_FINISHED, Giveaway, Participant, User, Winner
from ..utils import utcnow

# Единственный источник случайности — криптостойкий генератор ОС.
_rng = random.SystemRandom()


@dataclass
class DrawResult:
    winners: list[Winner]
    empty_places: list[int]
    participants: int


def _display_for(user: User | None, uid: int | None) -> str | None:
    if user:
        if user.full_name:
            return user.full_name
        if user.username:
            return f"@{user.username}"
    if uid:
        return f"ID {uid}"
    return None


async def run_draw(session: AsyncSession, giveaway: Giveaway) -> DrawResult:
    """Честный розыгрыш: победители выбираются равномерно случайно из участников.

    Здесь НЕТ механизма выбора/закрепления победителей — все участники равны,
    места раздаются перемешиванием пула через random.SystemRandom().
    """
    place_numbers = list(range(1, giveaway.winners_count + 1))
    prize_by_place = {p.place_number: p.prize for p in giveaway.places}

    part_ids = list(
        (
            await session.scalars(
                select(Participant.user_id).where(Participant.giveaway_id == giveaway.id)
            )
        ).all()
    )
    user_rows = (
        (await session.execute(select(User).where(User.user_id.in_(part_ids)))).scalars().all()
        if part_ids
        else []
    )
    users = {u.user_id: u for u in user_rows}

    pool = list(part_ids)
    _rng.shuffle(pool)

    winners: list[Winner] = []
    empty_places: list[int] = []
    for pn in place_numbers:
        if not pool:
            empty_places.append(pn)
            continue
        uid = pool.pop()
        user = users.get(uid)
        winners.append(
            Winner(
                giveaway_id=giveaway.id,
                place_number=pn,
                user_id=uid,
                username=user.username if user else None,
                display_name=_display_for(user, uid),
                prize=prize_by_place.get(pn, ""),
            )
        )

    # перезапись прошлых победителей: DELETE до INSERT, чтобы не нарушить UNIQUE(place)
    for old in list(giveaway.winners):
        await session.delete(old)
    await session.flush()
    winners.sort(key=lambda w: w.place_number)
    for w in winners:
        session.add(w)
    giveaway.status = STATUS_FINISHED
    giveaway.finished_at = utcnow()
    await session.flush()

    return DrawResult(winners=winners, empty_places=empty_places, participants=len(part_ids))
