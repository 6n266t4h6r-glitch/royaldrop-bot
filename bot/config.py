from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Настройки бота, читаются из .env."""

    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    bot_token: str
    database_url: str = "sqlite+aiosqlite:///giveaway.db"
    tz: str = "Europe/Moscow"

    # --- Yandex SmartCaptcha + Mini App (защита от ботов, доступна в РФ) ---
    smartcaptcha_sitekey: str | None = None  # клиентский ключ виджета
    smartcaptcha_secret: str | None = None   # серверный ключ для /validate
    webapp_short_name: str | None = None     # короткое имя Mini App из /newapp (опц.)
    webapp_url: str | None = None            # публичный HTTPS-адрес веб-сервиса
    web_host: str = "0.0.0.0"
    web_port: int = 8080

    # Прокси для обращений к Telegram API. Берётся из PROXY либо из
    # стандартных HTTPS_PROXY / HTTP_PROXY. Пусто — без прокси.
    proxy: str | None = Field(
        default=None,
        validation_alias=AliasChoices("PROXY", "HTTPS_PROXY", "HTTP_PROXY"),
    )

    @property
    def captcha_enabled(self) -> bool:
        """Капча через SmartCaptcha активна, если заданы оба ключа."""
        return bool(self.smartcaptcha_sitekey and self.smartcaptcha_secret)


settings = Settings()  # type: ignore[call-arg]
