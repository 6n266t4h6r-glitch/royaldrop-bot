from aiogram.fsm.state import State, StatesGroup


class CreateGiveaway(StatesGroup):
    title = State()
    post_mode = State()  # свой текст поста или авто
    custom_text = State()  # ввод своего текста поста
    description = State()
    photo = State()
    winners = State()  # число призовых мест
    prize_mode = State()  # одинаковый приз на все места или разные
    prize_all = State()  # один приз для всех мест
    prize = State()  # ввод приза для каждого места по очереди
    channels = State()  # каналы для обязательной подписки
    end_at = State()  # дата окончания
    target_count = State()  # авторозыгрыш по числу участников
    publish_channel = State()  # канал публикации
    confirm = State()


class Captcha(StatesGroup):
    """Прохождение капчи перед участием (deep-link)."""

    solving = State()
