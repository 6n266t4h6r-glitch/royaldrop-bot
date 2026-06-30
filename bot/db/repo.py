"""Доступ к данным. Все функции принимают активную AsyncSession."""
from __future__ import annotations

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from .models import (
    STATUS_FINISHED,
    STATUS_PUBLISHED,
    Giveaway,
    Participant,
    User,
)


# ---------- Пользователи ----------
async def upsert_user(session: AsyncSession, tg_user) -> User:
    user = await session.get(User, tg_user.id)
    if user is None:
        user = User(
            user_id=tg_user.id,
            username=tg_user.username,
            full_name=tg_user.full_name,
        )
        session.add(user)
    else:
        user.username = tg_user.username
        user.full_name = tg_user.full_name
    return user


async def upsert_user_raw(
    session: AsyncSession, user_id: int, username: str | None, full_name: str | None
) -> User:
    user = await session.get(User, user_id)
    if user is None:
        user = User(user_id=user_id, username=username, full_name=full_name)
        session.add(user)
    else:
        user.username = username
        user.full_name = full_name
    return user


async def get_user(session: AsyncSession, user_id: int) -> User | None:
    return await session.get(User, user_id)


# ---------- Розыгрыши ----------
async def get_giveaway(session: AsyncSession, gid: int) -> Giveaway | None:
    stmt = (
        select(Giveaway)
        .where(Giveaway.id == gid)
        .options(
            selectinload(Giveaway.places),
            selectinload(Giveaway.required_channels),
            selectinload(Giveaway.winners),
        )
        # перечитываем поверх identity-map, чтобы не получить устаревшие
        # коллекции (после розыгрыша объект уже в сессии)
        .execution_options(populate_existing=True)
    )
    return (await session.execute(stmt)).scalar_one_or_none()


async def list_giveaways(
    session: AsyncSession, created_by: int | None = None
) -> list[Giveaway]:
    stmt = select(Giveaway).order_by(Giveaway.created_at.desc())
    if created_by is not None:
        stmt = stmt.where(Giveaway.created_by == created_by)
    return list((await session.execute(stmt)).scalars().all())


async def create_giveaway(session: AsyncSession, **kwargs) -> Giveaway:
    giveaway = Giveaway(**kwargs)
    session.add(giveaway)
    await session.flush()
    return giveaway


async def try_claim_draw(session: AsyncSession, gid: int) -> bool:
    """Атомарно переводит published -> finished. True, если захват удался именно
    этим вызовом (защита от двойного подведения разными путями: таймер / по числу
    участников / ручной запуск)."""
    res = await session.execute(
        update(Giveaway)
        .where(Giveaway.id == gid, Giveaway.status == STATUS_PUBLISHED)
        .values(status=STATUS_FINISHED)
    )
    return res.rowcount == 1


# ---------- Участники ----------
async def add_participant(session: AsyncSession, gid: int, user_id: int) -> bool:
    """True — добавлен, False — уже участвовал."""
    exists = await session.scalar(
        select(Participant.id).where(
            Participant.giveaway_id == gid, Participant.user_id == user_id
        )
    )
    if exists:
        return False
    session.add(Participant(giveaway_id=gid, user_id=user_id))
    try:
        await session.flush()
    except IntegrityError:
        await session.rollback()
        return False
    return True


async def is_participant(session: AsyncSession, gid: int, user_id: int) -> bool:
    exists = await session.scalar(
        select(Participant.id).where(
            Participant.giveaway_id == gid, Participant.user_id == user_id
        )
    )
    return exists is not None


async def count_participants(session: AsyncSession, gid: int) -> int:
    return await session.scalar(
        select(func.count())
        .select_from(Participant)
        .where(Participant.giveaway_id == gid)
    ) or 0


async def list_participants(
    session: AsyncSession, gid: int, limit: int, offset: int
) -> list[tuple[Participant, User | None]]:
    stmt = (
        select(Participant, User)
        .join(User, User.user_id == Participant.user_id, isouter=True)
        .where(Participant.giveaway_id == gid)
        .order_by(Participant.joined_at)
        .limit(limit)
        .offset(offset)
    )
    return [tuple(row) for row in (await session.execute(stmt)).all()]
