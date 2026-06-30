"""Утилиты: работа со временем (всё в БД храним как наивный UTC)."""
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from .config import settings

LOCAL_TZ = ZoneInfo(settings.tz)

_INPUT_FORMATS = (
    "%Y-%m-%d %H:%M",
    "%d.%m.%Y %H:%M",
    "%d.%m.%Y %H:%M:%S",
    "%Y-%m-%d %H:%M:%S",
)


def utcnow() -> datetime:
    """Текущее время как наивный UTC (для сравнения с тем, что в БД)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def parse_local_dt(text: str) -> datetime | None:
    """Парсит дату в локальном TZ и возвращает наивный UTC. None при ошибке."""
    text = text.strip()
    for fmt in _INPUT_FORMATS:
        try:
            naive_local = datetime.strptime(text, fmt)
        except ValueError:
            continue
        aware_local = naive_local.replace(tzinfo=LOCAL_TZ)
        return aware_local.astimezone(timezone.utc).replace(tzinfo=None)
    return None


def to_local_str(dt: datetime | None) -> str:
    """Наивный UTC из БД -> строка в локальном TZ."""
    if dt is None:
        return "—"
    aware_utc = dt.replace(tzinfo=timezone.utc)
    return aware_utc.astimezone(LOCAL_TZ).strftime("%d.%m.%Y %H:%M")


def to_utc_aware(dt: datetime) -> datetime:
    """Наивный UTC из БД -> aware UTC (для планировщика)."""
    return dt.replace(tzinfo=timezone.utc)


def plural_places(n: int) -> str:
    """Склонение слова «место» по числу: 1 место, 2 места, 5 мест."""
    if 11 <= n % 100 <= 14:
        return "мест"
    last = n % 10
    if last == 1:
        return "место"
    if 2 <= last <= 4:
        return "места"
    return "мест"
