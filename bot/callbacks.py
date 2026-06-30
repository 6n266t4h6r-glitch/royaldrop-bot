"""CallbackData-фабрики для inline-кнопок."""
from aiogram.filters.callback_data import CallbackData


class Join(CallbackData, prefix="j"):
    """Кнопки под постом в канале. action: join | check."""

    action: str
    gid: int


class Cap(CallbackData, prefix="cap"):
    """Капча перед участием. action: answer | sub. value — выбранный ответ."""

    action: str
    gid: int
    value: int = 0


class GA(CallbackData, prefix="ga"):
    """Действия владельца над своим розыгрышем.

    action: menu | create | list | card | participants | pubnow |
            draw | draw_yes | cancel | cancel_yes
    page — для пагинации списка участников.
    """

    action: str
    gid: int
    page: int = 0
