import html

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import InlineKeyboardButton as Btn, InlineKeyboardMarkup as Markup, Message

from app import db
from app.emojis import E_LOCK
from app.journal import AuthError
from app.loader import bot
from app.logs import log
from app.sync import register_source
from app.ui import safe_delete

router = Router()


class Login(StatesGroup):
    login = State()
    password = State()

CANCEL_KB = Markup(inline_keyboard=[[Btn(text="Отмена", callback_data="cancel")]])

CONSENT_TEXT = (
    f"{E_LOCK} <b>Перед подключением группы</b>\n\n"
    "<b>Что делает бот:</b>\n"
    "1. использует логин и пароль только чтобы входить на journalka и брать расписание группы;\n"
    "2. хранит пароль в зашифрованном виде;\n"
    "3. сразу удаляет ваше сообщение с паролем из чата;\n"
    "4. удаляет пароль по кнопке «Удалить мой пароль» в любой момент.\n\n"
)


async def begin_login(chat_id: int, state: FSMContext):
    await state.clear()
    await bot.send_message(
        chat_id,
        CONSENT_TEXT,
        parse_mode="HTML",
        reply_markup=Markup(inline_keyboard=[[
            Btn(text="Согласен, продолжить", callback_data="ok"),
            Btn(text="Отмена", callback_data="cancel"),
        ]]),
    )


async def ask_login(chat_id: int, state: FSMContext):
    await state.set_state(Login.login)
    await bot.send_message(
        chat_id,
        "Введите логин от journalka (староста или любой студент группы).",
        reply_markup=CANCEL_KB,
    )


@router.message(Login.login, F.chat.type == "private", F.text)
async def got_login(m: Message, state: FSMContext):
    await state.update_data(login=m.text.strip())
    await safe_delete(m)
    await state.set_state(Login.password)
    await m.answer("Теперь введите пароль.", reply_markup=CANCEL_KB)


@router.message(Login.password, F.chat.type == "private", F.text)
async def got_password(m: Message, state: FSMContext):
    login = (await state.get_data()).get("login", "")
    password = m.text
    await safe_delete(m)
    await state.clear()
    try:
        gid, name = await register_source(login, password, m.from_user.id)
    except AuthError:
        await m.answer(
            "Не удалось войти: проверьте логин и пароль.",
            reply_markup=Markup(inline_keyboard=[[Btn(text="Повторить", callback_data="sv")]]),
        )
        return
    except Exception:
        log.exception("Ошибка входа")
        await m.answer("Сайт не отвечает. Попробуйте позже.")
        return
    async with db.pool.acquire() as c:
        await c.execute(
            "INSERT INTO bindings (chat_id, group_id, set_by) VALUES ($1,$2,$3) ON CONFLICT DO NOTHING",
            m.chat.id, gid, m.from_user.id,
        )
    await m.answer(
        f"Группа подключена: <b>{html.escape(name)}</b>\nРасписание обновляется раз в сутки.",
        parse_mode="HTML",
        reply_markup=Markup(
            inline_keyboard=[
                [Btn(text="Расписание", callback_data="d:0")],
                [Btn(text="Удалить мой пароль", callback_data="lo")],
            ]
        ),
    )
