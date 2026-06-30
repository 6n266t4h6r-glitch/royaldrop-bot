from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ..utils import utcnow
from .base import Base

# Статусы розыгрыша
STATUS_DRAFT = "draft"
STATUS_PUBLISHED = "published"
STATUS_FINISHED = "finished"
STATUS_CANCELLED = "cancelled"


class User(Base):
    """Пользователь, который хоть раз взаимодействовал с ботом."""

    __tablename__ = "users"

    user_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    username: Mapped[str | None] = mapped_column(String(64))
    full_name: Mapped[str | None] = mapped_column(String(256))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Giveaway(Base):
    __tablename__ = "giveaways"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(256))
    description: Mapped[str] = mapped_column(Text, default="")
    # свой текст поста (HTML из message.html_text); если задан — используется вместо авто-сборки
    custom_text: Mapped[str | None] = mapped_column(Text)
    photo_file_id: Mapped[str | None] = mapped_column(String(256))

    # Канал публикации и id поста (для редактирования счётчика и итогов)
    channel: Mapped[str | None] = mapped_column(String(128))
    message_id: Mapped[int | None] = mapped_column(Integer)

    status: Mapped[str] = mapped_column(String(16), default=STATUS_DRAFT)
    winners_count: Mapped[int] = mapped_column(Integer, default=1)

    # Условия завершения (любое можно не задавать; ручной запуск всегда доступен)
    end_at: Mapped[datetime | None] = mapped_column(DateTime)
    target_count: Mapped[int | None] = mapped_column(Integer)

    # Защита от ботов: участие через капчу в боте (deep-link)
    captcha: Mapped[bool] = mapped_column(Boolean, default=False)

    created_by: Mapped[int] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)

    places: Mapped[list[Place]] = relationship(
        back_populates="giveaway",
        cascade="all, delete-orphan",
        order_by="Place.place_number",
    )
    required_channels: Mapped[list[RequiredChannel]] = relationship(
        cascade="all, delete-orphan"
    )
    participants: Mapped[list[Participant]] = relationship(
        back_populates="giveaway", cascade="all, delete-orphan"
    )
    winners: Mapped[list[Winner]] = relationship(
        cascade="all, delete-orphan", order_by="Winner.place_number"
    )


class Place(Base):
    """Призовое место с описанием приза."""

    __tablename__ = "places"
    __table_args__ = (UniqueConstraint("giveaway_id", "place_number"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    giveaway_id: Mapped[int] = mapped_column(
        ForeignKey("giveaways.id", ondelete="CASCADE")
    )
    place_number: Mapped[int] = mapped_column(Integer)
    prize: Mapped[str] = mapped_column(Text, default="")

    giveaway: Mapped[Giveaway] = relationship(back_populates="places")


class RequiredChannel(Base):
    """Канал, подписка на который обязательна для участия."""

    __tablename__ = "required_channels"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    giveaway_id: Mapped[int] = mapped_column(
        ForeignKey("giveaways.id", ondelete="CASCADE")
    )
    # ref — то, что принимает get_chat_member: "@username" или "-100..."
    ref: Mapped[str] = mapped_column(String(128))
    title: Mapped[str | None] = mapped_column(String(256))
    url: Mapped[str | None] = mapped_column(String(256))


class Participant(Base):
    __tablename__ = "participants"
    __table_args__ = (UniqueConstraint("giveaway_id", "user_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    giveaway_id: Mapped[int] = mapped_column(
        ForeignKey("giveaways.id", ondelete="CASCADE")
    )
    user_id: Mapped[int] = mapped_column(BigInteger)
    joined_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    giveaway: Mapped[Giveaway] = relationship(back_populates="participants")


class Winner(Base):
    """Итог розыгрыша по каждому месту."""

    __tablename__ = "winners"
    __table_args__ = (UniqueConstraint("giveaway_id", "place_number"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    giveaway_id: Mapped[int] = mapped_column(
        ForeignKey("giveaways.id", ondelete="CASCADE")
    )
    place_number: Mapped[int] = mapped_column(Integer)
    user_id: Mapped[int | None] = mapped_column(BigInteger)
    username: Mapped[str | None] = mapped_column(String(64))
    display_name: Mapped[str | None] = mapped_column(String(256))
    prize: Mapped[str] = mapped_column(Text, default="")
