import re
import time

from aiogram import Router
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import InlineKeyboardMarkup as Markup, Message

from app.db import bind, get_group
from app.handlers.iphone_widget import begin_widget
from app.handlers.login import begin_login
from app.screens import next_screen, screen
from app.logs import log
from app.ui import safe_delete, send_screen
from app.widget import send_day_widget

router = Router()

_LAST_CMD: dict[tuple[int, int], float] = {}


def real_command(m: Message) -> bool:
    if m.from_user is None or m.from_user.is_bot or not m.text:
        return False
    if m.forward_origin is not None:
        return False
    ents = m.entities or []
    if not ents or ents[0].type != "bot_command" or ents[0].offset != 0:
        return False
    key = (m.chat.id, m.from_user.id)
    now = time.time()
    if now - _LAST_CMD.get(key, 0) < 2:
        return False
    _LAST_CMD[key] = now
    return True


@router.message(Command("n"))
async def cmd_n(m: Message):
    if not real_command(m):
        return
    await safe_delete(m)
    text, kb = await next_screen(m.chat.id)
    await send_screen(m, text, kb)


@router.message(Command("s"))
async def cmd_s(m: Message):
    if not real_command(m):
        return
    await safe_delete(m)
    text, kb = await screen(m.chat.id)
    await send_screen(m, text, kb)


@router.message(Command("test"))
async def cmd_test(m: Message):
    if not real_command(m):
        return
    await safe_delete(m)
    if m.chat.type != "private":
        await send_screen(
            m, "Виджеты пока работают только в личном чате с ботом. Откройте бота и отправьте /test.",
            Markup(inline_keyboard=[]),
        )
        return
    try:
        await send_day_widget(m.chat.id)
    except TelegramBadRequest as e:
        log.warning("Не удалось отправить виджет: %s", e)
        await m.answer(f"Не удалось отправить виджет: {e.message}")


@router.message(CommandStart())
async def cmd_start(m: Message, command: CommandObject, state: FSMContext):
    arg = command.args or ""
    await safe_delete(m)
    if m.chat.type == "private":
        if arg == "starosta":
            await begin_login(m.chat.id, state)
            return
        if arg == "widget":
            await begin_widget(m.chat.id, state)
            return
        if re.fullmatch(r"g\d+", arg) and await get_group(int(arg[1:])):
            await bind(m.chat.id, int(arg[1:]), m.from_user.id)
    text, kb = await screen(m.chat.id)
    await send_screen(m, text, kb)
