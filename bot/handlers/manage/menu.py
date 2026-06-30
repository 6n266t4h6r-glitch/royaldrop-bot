from aiogram import Bot, F, Router
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from ... import texts
from ...callbacks import GA
from ...db import repo
from ...keyboards import manage_kb
from .. import captcha
from . import common

# Меню доступно всем: создавать розыгрыши может любой пользователь.
# Этот роутер подключается раньше giveaway_crud, поэтому команды здесь
# (в т.ч. /start) прерывают незавершённый FSM-сценарий создания.
router = Router()


@router.message(CommandStart())
async def cmd_start(
    message: Message,
    command: CommandObject,
    state: FSMContext,
    session: AsyncSession,
    bot: Bot,
) -> None:
    await state.clear()  # /start всегда прерывает текущий сценарий
    payload = command.args
    # deep-link на участие с капчой: t.me/<bot>?start=ga_<id>
    if payload and payload.startswith("ga_") and payload[3:].isdigit():
        await captcha.begin(message, int(payload[3:]), message.from_user, session, bot, state)
        return
    await repo.upsert_user(session, message.from_user)
    await message.answer(texts.START_USER, reply_markup=manage_kb.main_menu())


@router.message(Command("menu"))
async def cmd_menu(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer(texts.MENU, reply_markup=manage_kb.main_menu())


@router.callback_query(GA.filter(F.action == "menu"))
async def on_menu(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await common.safe_edit(callback, texts.MENU, manage_kb.main_menu())
    await callback.answer()


@router.callback_query(GA.filter(F.action == "list"))
async def on_list(callback: CallbackQuery, session: AsyncSession) -> None:
    # каждый видит только свои розыгрыши
    items = await repo.list_giveaways(session, created_by=callback.from_user.id)
    if not items:
        await common.safe_edit(
            callback, "Розыгрышей пока нет. Создайте первый.", manage_kb.main_menu()
        )
    else:
        await common.safe_edit(
            callback, "📋 <b>Мои розыгрыши</b>", manage_kb.giveaways_list_kb(items)
        )
    await callback.answer()


@router.callback_query(GA.filter(F.action == "card"))
async def on_card(callback: CallbackQuery, callback_data: GA, session: AsyncSession) -> None:
    g = await repo.get_giveaway(session, callback_data.gid)
    if not g or not common.can_manage(callback.from_user.id, g):
        await callback.answer("Розыгрыш не найден", show_alert=True)
        return
    await common.show_card(callback, session, g)
    await callback.answer()
