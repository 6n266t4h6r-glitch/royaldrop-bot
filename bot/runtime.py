"""Рантайм-значения, известные только после старта бота."""

bot_username: str | None = None


def set_bot_username(username: str | None) -> None:
    global bot_username
    bot_username = username
