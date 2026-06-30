from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from ..config import settings


class Base(DeclarativeBase):
    pass


engine = create_async_engine(settings.database_url, echo=False)
Session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


async def init_db() -> None:
    """Создаёт таблицы, если их ещё нет, и доращивает недостающие колонки."""
    from . import models  # noqa: F401  (регистрируем модели в metadata)

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await _ensure_columns(conn)


async def _ensure_columns(conn) -> None:
    """Лёгкая авто-миграция для SQLite: добавляет новые колонки в старую БД."""
    if engine.dialect.name != "sqlite":
        return
    rows = (await conn.exec_driver_sql("PRAGMA table_info(giveaways)")).fetchall()
    cols = {r[1] for r in rows}
    if "captcha" not in cols:
        await conn.exec_driver_sql(
            "ALTER TABLE giveaways ADD COLUMN captcha BOOLEAN NOT NULL DEFAULT 0"
        )
    if "custom_text" not in cols:
        await conn.exec_driver_sql("ALTER TABLE giveaways ADD COLUMN custom_text TEXT")
