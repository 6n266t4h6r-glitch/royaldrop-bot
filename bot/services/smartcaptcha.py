"""Серверная проверка токена Yandex SmartCaptcha."""
import logging

import aiohttp

from ..config import settings

logger = logging.getLogger(__name__)

_VALIDATE_URL = "https://smartcaptcha.yandexcloud.net/validate"


async def verify(token: str, remote_ip: str | None = None) -> bool:
    """True, если SmartCaptcha подтвердил, что это человек."""
    if not settings.smartcaptcha_secret:
        logger.warning("SmartCaptcha secret не задан — проверка невозможна")
        return False
    if not token:
        return False
    params = {"secret": settings.smartcaptcha_secret, "token": token}
    if remote_ip:
        params["ip"] = remote_ip
    try:
        async with aiohttp.ClientSession() as http:
            async with http.get(
                _VALIDATE_URL, params=params, timeout=aiohttp.ClientTimeout(total=10)
            ) as resp:
                data = await resp.json()
    except Exception as e:  # noqa: BLE001 — сеть/таймаут/формат
        logger.warning("Ошибка validate SmartCaptcha: %s", e)
        return False
    if data.get("status") != "ok":
        logger.info("SmartCaptcha отклонил токен: %s", data)
    return data.get("status") == "ok"
