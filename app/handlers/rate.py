import html

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton as Btn, InlineKeyboardMarkup as Markup, Message

from app import autorate
from app.autorate import dlog
from app.config import ADMIN_IDS
from app.emojis import (
    E_CONSENT, E_ERR, E_NONE, E_OK, E_SHIELD, E_STAR, E_TRASH,
    ID_BACK, ID_CHECK, ID_HIDE, ID_OFF, ID_ON, ID_REFRESH, ID_TRASH, ID_USERS,
)
from app.journal import AuthError
from app.loader import bot
from app.logs import log
from app.sync import register_source
from app.ui import safe_delete, show


router = Router()
PRIVATE = F.chat.type == "private"
NOT_PRIVATE = "Авто-оценка настраивается в личке с ботом."


class RateLogin(StatesGroup):
    login = State()
    password = State()


CANCEL_KB = Markup(inline_keyboard=[[Btn(text="Отмена", icon_custom_emoji_id=ID_OFF, callback_data="ra:show")]])

CONSENT_TEXT = (
    f"{E_CONSENT} <b>Перед подключением авто-оценки</b>\n\n"
    "<b>Что делает бот:</b>\n"
    "1. входит в журнал под вашим логином и после каждой пары ставит 5 звёзд обоим блокам;\n"
    "2. хранит пароль в зашифрованном виде;\n"
    "3. сразу удаляет ваше сообщение с паролем из чата;\n"
    "4. удаляет пароль по кнопке «Удалить пароль» в любой момент."
)

CONSENT_KB = Markup(inline_keyboard=[[
    Btn(text="Согласен, продолжить", style="success", callback_data="ra:ok"),
    Btn(text="Отмена", icon_custom_emoji_id=ID_OFF, callback_data="ra:cancel"),
]])

LOGIN_TEXT = f"{E_STAR} <b>Авто-оценка</b>\n\nВведите логин от журнала."
PASSWORD_TEXT = f"{E_SHIELD} Теперь пароль. Бот сразу удалит ваше сообщение."
SAVED_HTML = f"{E_OK} Вход сохранён, авто-оценка включена."


async def drop_prompt(chat_id: int, message_id: int | None):
    if not message_id:
        return
    try:
        await bot.delete_message(chat_id, message_id)
    except Exception:
        pass


async def ask_login_here(cb: CallbackQuery, state: FSMContext):
    await state.set_state(RateLogin.login)
    await state.update_data(prompt_id=cb.message.message_id)
    await show(cb, LOGIN_TEXT, CANCEL_KB)


async def status_kb(user_id: int) -> Markup:
    st = await autorate.get_state(user_id)
    on = bool(st and st["enabled"])
    first = (
        Btn(text="Выключить", icon_custom_emoji_id=ID_OFF, callback_data="ra:tog")
        if on else
        Btn(text="Включить", icon_custom_emoji_id=ID_ON, style="success", callback_data="ra:tog")
    )
    rows = [
        [first, Btn(text="Проверить сейчас", icon_custom_emoji_id=ID_CHECK, callback_data="ra:now")],
        [Btn(text="Сменить вход", icon_custom_emoji_id=ID_USERS, callback_data="ra:chg"),
         Btn(text="Удалить пароль", icon_custom_emoji_id=ID_TRASH, callback_data="ra:del")],
        [Btn(text="Расписание", callback_data="d:0"),
         Btn(text="Скрыть окно", icon_custom_emoji_id=ID_HIDE, style="danger", callback_data="x")],
    ]
    if user_id in ADMIN_IDS:
        dry = await autorate.is_dry(user_id)
        rows.append([Btn(text="Режим: пробный" if dry else "Режим: боевой", callback_data="ra:dry")])
        if autorate.DEBUG:
            rows.append([Btn(text="Лог", callback_data="ra:log"), Btn(text="Запросы", callback_data="ra:net")])
    return Markup(inline_keyboard=rows)


async def home(user_id: int, note_html: str = ""):
    if await autorate.is_connected(user_id):
        return await autorate.status_text(user_id, note_html=note_html), await status_kb(user_id)
    return CONSENT_TEXT, CONSENT_KB


@router.message(Command("rate"), PRIVATE)
async def cmd_rate(m: Message, state: FSMContext):
    await state.clear()
    await safe_delete(m)
    text, kb = await home(m.from_user.id)
    await m.answer(text, parse_mode="HTML", reply_markup=kb)


@router.callback_query(F.data == "ar")
async def open_from_schedule(cb: CallbackQuery, state: FSMContext):
    if cb.message is None or cb.message.chat.type != "private":
        await cb.answer(NOT_PRIVATE, show_alert=True)
        return
    await state.clear()
    await show(cb, *await home(cb.from_user.id))
    await cb.answer()


@router.message(RateLogin.login, PRIVATE, F.text, ~F.text.startswith("/"))
async def got_login(m: Message, state: FSMContext):
    data = await state.get_data()
    await safe_delete(m)
    await drop_prompt(m.chat.id, data.get("prompt_id"))
    await state.set_state(RateLogin.password)
    sent = await m.answer(PASSWORD_TEXT, parse_mode="HTML", reply_markup=CANCEL_KB)
    await state.update_data(login=m.text.strip(), prompt_id=sent.message_id)


@router.message(RateLogin.password, PRIVATE, F.text, ~F.text.startswith("/"))
async def got_password(m: Message, state: FSMContext):
    uid = m.from_user.id
    data = await state.get_data()
    login = data.get("login", "")
    password = m.text
    await safe_delete(m)
    await drop_prompt(m.chat.id, data.get("prompt_id"))
    await state.clear()
    dlog("проверка входа %s•••", login[:2])
    try:
        await register_source(login, password, uid)
    except AuthError:
        dlog("вход не принят")
        await m.answer(
            f"{E_ERR} Не удалось войти: проверьте логин и пароль.", parse_mode="HTML",
            reply_markup=Markup(inline_keyboard=[[
                Btn(text="Повторить", icon_custom_emoji_id=ID_REFRESH, callback_data="ra:chg")
            ]]),
        )
        return
    except Exception:
        log.exception("Авто-оценка: ошибка входа")
        await m.answer(f"{E_ERR} Журнал не отвечает, попробуйте позже.", parse_mode="HTML")
        return
    await autorate.set_login(uid, login)
    await autorate.set_enabled(uid, True)
    await autorate.build_plan()
    dlog("вход сохранён, авто-оценка включена")
    await m.answer(
        await autorate.status_text(uid, note_html=SAVED_HTML), parse_mode="HTML", reply_markup=await status_kb(uid),
    )


@router.callback_query(F.data.startswith("ra:"))
async def on_rate_cb(cb: CallbackQuery, state: FSMContext):
    uid = cb.from_user.id
    if cb.message is None or cb.message.chat.type != "private":
        await cb.answer(NOT_PRIVATE, show_alert=True)
        return
    arg = cb.data[3:]
    note_html = ""

    if arg in ("chg", "start"):
        await ask_login_here(cb, state)
        await cb.answer()
        return
    await state.clear()

    if arg == "ok":
        src = await autorate.own_source(uid)
        if src:
            await autorate.set_login(uid, src["login"])
            await autorate.set_enabled(uid, True)
            await autorate.build_plan()
            note_html = SAVED_HTML
        else:
            await ask_login_here(cb, state)
            await cb.answer()
            return
    elif arg == "cancel":
        await safe_delete(cb.message)
        await cb.answer()
        return
    elif arg == "del":
        await autorate.remove_login(uid)
        await autorate.build_plan()
        await show(
            cb, f"{E_TRASH} Пароль удалён, авто-оценка выключена.",
            Markup(inline_keyboard=[[Btn(text="Подключить заново", icon_custom_emoji_id=ID_BACK, callback_data="ra:start")]]),
        )
        await cb.answer()
        return
    elif arg == "tog":
        st = await autorate.get_state(uid)
        on = not (st and st["enabled"])
        await autorate.set_enabled(uid, on)
        await autorate.build_plan()
        dlog("переключатель: %s", "включена" if on else "выключена")
    elif arg == "now":
        await show(cb, "Смотрю, есть ли что оценивать…", Markup(inline_keyboard=[]))
        try:
            r = await autorate.rate_now(uid)
            if r["note"] == autorate.NOTHING:
                note_html = f"{autorate.NOTHING} {E_NONE}"
            elif r["note"]:
                note_html = (f"{E_ERR} " if r.get("err") else "") + html.escape(r["note"])
            elif r["dry"]:
                note_html = f"Ждали оценки: {r['found']}, ничего не нажато (пробный режим)."
            else:
                note_html = f"Поставил оценок: {r['sent']}"
                if r["errors"]:
                    note_html = f"{E_ERR} {note_html}, ошибок: {r['errors']}"
        except Exception:
            log.exception("Ошибка авто-оценки")
            note_html = f"{E_ERR} Что-то сломалось, попробуйте позже."
    elif arg == "show":
        if not await autorate.is_connected(uid):
            await safe_delete(cb.message)
            await cb.answer()
            return
    elif uid in ADMIN_IDS and arg == "dry":
        await autorate.set_dry(uid, not await autorate.is_dry(uid))
        dlog("режим: %s", "пробный" if await autorate.is_dry(uid) else "боевой")
    elif uid in ADMIN_IDS and arg == "net":
        lines = list(autorate.NET_LOG)[-14:]
        body = html.escape("\n".join(lines) or "пока пусто, нажмите «Проверить сейчас»")[-3300:]
        await show(cb, f"<b>Запросы к журналу</b> (последние)\n\n<pre>{body}</pre>", Markup(inline_keyboard=[[
            Btn(text="Обновить", callback_data="ra:net"), Btn(text="Назад", callback_data="ra:show")]]))
        await cb.answer()
        return
    elif uid in ADMIN_IDS and arg == "log":
        lines = list(autorate.DEBUG_LOG)[-25:]
        text = "<b>Лог авто-оценки</b> (последние строки)\n\n<pre>" + html.escape("\n".join(lines) or "пока пусто")[-3300:] + "</pre>"
        await show(cb, text, Markup(inline_keyboard=[[
            Btn(text="Обновить", callback_data="ra:log"), Btn(text="Назад", callback_data="ra:show")]]))
        await cb.answer()
        return
    await show(cb, await autorate.status_text(uid, note_html=note_html), await status_kb(uid))
    await cb.answer()
