import json
import re
import time
from pathlib import Path

import aiohttp
from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    BufferedInputFile,
    CallbackQuery,
    FSInputFile,
    InlineKeyboardButton as Btn,
    InlineKeyboardMarkup as Markup,
    Message,
)

from app import db
from app.config import WIDGET_PUBLIC_URL, WIDGET_SECRET, WIDGET_URL
from app.emojis import (
    E_APPLE, E_CHECKING, E_ERR, E_SHIELD, E_STAR, E_WIDGET, ID_DOWNLOAD, ID_OFF, ID_PALETTE, ID_REFRESH, NUM,
)
from app.journal import AuthError, JournalClient
from app.loader import bot
from app.logs import log
from app.ui import safe_delete

router = Router()


class WidgetLogin(StatesGroup):
    login = State()
    password = State()

CANCEL_KB = Markup(inline_keyboard=[[Btn(text="Отмена", icon_custom_emoji_id=ID_OFF, callback_data="wgc")]])

CONSENT_TEXT = (
    f"{E_APPLE} <b>Виджет для iPhone</b>\n\n"
    "Расписание прямо на экране телефона: что идёт сейчас и что дальше.\n\n"
    "<b>Что важно знать:</b>\n"
    "1. логин и пароль передаются на сервер виджета и хранятся там, чтобы виджет сам входил в журнал;\n"
    "2. ваше сообщение с паролем бот сразу удалит из чата;\n"
    "3. нужно бесплатное приложение Scriptable.\n\n"
    "Продолжить?"
)

LOGIN_TEXT = f"{E_STAR} <b>Виджет</b>\n\nВведите логин от журнала."
PASSWORD_TEXT = f"{E_SHIELD} Теперь пароль. Бот сразу удалит ваше сообщение."
SCRIPTABLE_URL = "https://apps.apple.com/app/id1405459188"

VERSIONS = {
    "1": ("Версия 1", "/api/widget/script"),
    "2": ("Версия 2", "/api/widget/script/v2"),
}

PREVIEW_PATH = Path(__file__).resolve().parent.parent / "assets" / "widget_preview.jpg"
_preview_file_id: str | None = None

CHOOSE_TEXT = (
    f"{E_WIDGET} <b>Выберите виджет</b>\n\n"
    f"{NUM[1]} <b>Версия 1</b> — яркие карточки: «Сейчас» с таймером до конца пары и «Дальше» с полосой прогресса.\n"
    f"{NUM[2]} <b>Версия 2</b> — минимализм: компактный список пар с временем, аудиторией и экзаменами.\n\n"
    "<i>Пример обеих версий на фото выше. Позже можно выбрать другую.</i>"
)

INSTALL_TEXT = (
    f"{E_WIDGET} <b>{{title}} готова</b>\n\n"
    "1. Установите <b>Scriptable</b>, если его ещё нет.\n"
    "2. Нажмите на файл, затем «Поделиться» и выберите <b>Scriptable</b>.\n"
    "3. Нажмите «<b>Add to My Script</b>» под текстом.\n"
    "4. Добавьте виджет Scriptable на экран и выберите этот скрипт.\n\n"
    f"{E_ERR} <i>В файле ваш личный ключ, отправляйте его только себе. "
    "Одногруппникам достаточно открыть бота и отправить /widget.</i>"
)

_KEYS: dict[int, str] = {}
MAX_STORED = 200

_LAST: dict[int, float] = {}
COOLDOWN = 20


async def _del(chat_id: int, message_id: int | None):
    if not message_id:
        return
    try:
        await bot.delete_message(chat_id, message_id)
    except Exception:
        pass


async def begin_widget(chat_id: int, state: FSMContext):
    await state.clear()
    await bot.send_message(
        chat_id,
        CONSENT_TEXT,
        parse_mode="HTML",
        reply_markup=Markup(inline_keyboard=[
            [Btn(text="Согласен, продолжить", style="success", callback_data="wgok")],
            [Btn(text="Скачать Scriptable", icon_custom_emoji_id=ID_DOWNLOAD, url=SCRIPTABLE_URL)],
            [Btn(text="Отмена", icon_custom_emoji_id=ID_OFF, callback_data="wgc")],
        ]),
    )


@router.message(Command("widget"), F.chat.type == "private")
async def cmd_widget(m: Message, state: FSMContext):
    await safe_delete(m)
    await begin_widget(m.chat.id, state)


@router.callback_query(F.data == "wg")
async def cb_widget(cb: CallbackQuery, state: FSMContext):
    if cb.message is None:
        await cb.answer("Отправьте /widget боту в личные сообщения.", show_alert=True)
        return
    if cb.message.chat.type != "private":
        await cb.answer(
            "Виджет настраивается в личке с ботом: откройте бота и отправьте /widget.",
            show_alert=True,
        )
        return
    await begin_widget(cb.message.chat.id, state)
    await cb.answer()


@router.callback_query(F.data == "wgok")
async def cb_widget_ok(cb: CallbackQuery, state: FSMContext):
    if cb.message is None or cb.message.chat.type != "private":
        await cb.answer()
        return
    chat_id = cb.message.chat.id
    await _del(chat_id, cb.message.message_id)
    await state.set_state(WidgetLogin.login)
    prompt = await bot.send_message(chat_id, LOGIN_TEXT, parse_mode="HTML", reply_markup=CANCEL_KB)
    await state.update_data(prompt_id=prompt.message_id)
    await cb.answer()


@router.callback_query(F.data == "wgc")
async def cb_cancel(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    if cb.message is not None:
        await _del(cb.message.chat.id, cb.message.message_id)
    await cb.answer()


@router.message(WidgetLogin.login, F.chat.type == "private", F.text, ~F.text.startswith("/"))
async def got_login(m: Message, state: FSMContext):
    data = await state.get_data()
    await _del(m.chat.id, data.get("prompt_id"))
    await safe_delete(m)
    await state.set_state(WidgetLogin.password)
    prompt = await m.answer(PASSWORD_TEXT, parse_mode="HTML", reply_markup=CANCEL_KB)
    await state.update_data(login=m.text.strip(), prompt_id=prompt.message_id)


async def _check_credentials(login: str, password: str):
    cl = JournalClient(login, password)
    try:
        await cl.get("/api/dashboard/user-info")
    finally:
        await cl.close()


async def _create_key(tg_id: int, login: str, password: str) -> str:
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as s:
        async with s.post(
            f"{WIDGET_URL}/api/widget/newuser",
            json={"tg_id": tg_id, "login": login, "password": password},
            headers={"X-Bot-Secret": WIDGET_SECRET},
        ) as r:
            if r.status != 201:
                raise RuntimeError(f"newuser: HTTP {r.status}")
            key = (await r.json())["key"]
    if not re.fullmatch(r"[0-9A-Za-z_-]{8,128}", str(key)):
        raise RuntimeError("newuser: неожиданный формат ключа")
    return str(key)

ICON_COLORS = {"1": "light-gray", "2": "blue"}


def _build_scriptable(script: str, version: str) -> bytes:
    data = {
        "always_run_in_app": False,
        "icon": {"color": ICON_COLORS.get(version, "light-gray"), "glyph": "magic"},
        "name": f"IT TOP WIDGET V{version} STYLE",
        "script": script,
        "share_sheet_inputs": [],
    }
    return json.dumps(data, ensure_ascii=False, indent=2, separators=(",", " : ")).encode("utf-8")


async def _fetch_script(key: str, version: str = "1") -> str:
    path = VERSIONS[version][1]
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as s:
        async with s.get(f"{WIDGET_URL}{path}", params={"key": key}) as r:
            if r.status != 200:
                raise RuntimeError(f"script: HTTP {r.status}")
            text = await r.text()
    return (
        text.replace("{{KEY}}", key)
        .replace("{{API_KEY}}", key)
        .replace("{{BASE_URL}}", WIDGET_PUBLIC_URL)
    )


@router.message(WidgetLogin.password, F.chat.type == "private", F.text, ~F.text.startswith("/"))
async def got_password(m: Message, state: FSMContext):
    data = await state.get_data()
    login = data.get("login", "")
    password = m.text
    await _del(m.chat.id, data.get("prompt_id"))
    await safe_delete(m)
    await state.clear()

    if not WIDGET_URL or not WIDGET_SECRET:
        await m.answer(f"{E_ERR} Виджет пока не настроен на сервере.", parse_mode="HTML")
        return

    now = time.time()
    if now - _LAST.get(m.from_user.id, 0) < COOLDOWN:
        await m.answer(f"{E_ERR} Слишком часто. Подождите немного и повторите.", parse_mode="HTML")
        return
    _LAST[m.from_user.id] = now

    status = await m.answer(f"{E_CHECKING} Проверяю данные…", parse_mode="HTML")
    try:
        await _check_credentials(login, password)
    except AuthError:
        await status.edit_text(
            f"{E_ERR} Не удалось войти: проверьте логин и пароль.", parse_mode="HTML",
            reply_markup=Markup(inline_keyboard=[[
                Btn(text="Повторить", icon_custom_emoji_id=ID_REFRESH, callback_data="wg")
            ]]),
        )
        return
    except Exception:
        log.exception("Проверка входа для виджета")
        await status.edit_text(f"{E_ERR} Журнал не отвечает, попробуйте позже.", parse_mode="HTML")
        return

    try:
        key = await _create_key(m.from_user.id, login, password)
    except Exception:
        log.exception("Сервер виджета")
        await status.edit_text(f"{E_ERR} Сервер виджета недоступен, попробуйте позже.", parse_mode="HTML")
        return

    await status.delete()
    _KEYS[m.from_user.id] = key
    while len(_KEYS) > MAX_STORED:
        _KEYS.pop(next(iter(_KEYS)))
    await send_choice(m.chat.id)


def _scriptable_btn() -> Btn:
    return Btn(text="Скачать Scriptable", icon_custom_emoji_id=ID_DOWNLOAD, url=SCRIPTABLE_URL)


def _choice_kb() -> Markup:
    return Markup(inline_keyboard=[
        [
            Btn(text=VERSIONS["1"][0], callback_data="wgv:1"),
            Btn(text=VERSIONS["2"][0], callback_data="wgv:2"),
        ],
        [_scriptable_btn()],
    ])


async def send_choice(chat_id: int):
    global _preview_file_id
    kb = _choice_kb()
    if _preview_file_id or PREVIEW_PATH.exists():
        try:
            msg = await bot.send_photo(
                chat_id,
                _preview_file_id or FSInputFile(PREVIEW_PATH),
                caption=CHOOSE_TEXT,
                parse_mode="HTML",
                reply_markup=kb,
            )
            if msg.photo:
                _preview_file_id = msg.photo[-1].file_id
            return
        except Exception:
            log.warning("Виджет: не удалось отправить фото с примером", exc_info=True)
    await bot.send_message(chat_id, CHOOSE_TEXT.replace("на фото выше", "на фото"), parse_mode="HTML", reply_markup=kb)


@router.callback_query(F.data.startswith("wgv:"))
async def cb_choose_version(cb: CallbackQuery):
    version = cb.data.split(":", 1)[1]
    if version not in VERSIONS or cb.message is None:
        await cb.answer()
        return
    key = _KEYS.get(cb.from_user.id)
    if not key:
        await cb.answer("Время выбора истекло. Нажмите «Виджет» и войдите заново.", show_alert=True)
        return
    try:
        script = await _fetch_script(key, version)
    except Exception:
        log.exception("Сервер виджета: загрузка скрипта")
        await cb.answer("Сервер виджета недоступен. Попробуйте позже.", show_alert=True)
        return

    try:
        await db.add_widget_pick(cb.from_user.id, version)
    except Exception:
        log.warning("Виджет: не удалось записать выбор версии", exc_info=True)

    chat_id = cb.message.chat.id
    title = VERSIONS[version][0]
    await cb.answer()
    await _del(chat_id, cb.message.message_id)
    await bot.send_document(
        chat_id,
        BufferedInputFile(_build_scriptable(script, version), filename=f"IT_TOP_Widget_v{version}.scriptable"),
        caption=INSTALL_TEXT.format(title=title),
        parse_mode="HTML",
        reply_markup=Markup(inline_keyboard=[
            [_scriptable_btn()],
            [Btn(text="Выбрать другую версию", icon_custom_emoji_id=ID_PALETTE, callback_data="wgp")],
        ]),
    )


@router.callback_query(F.data == "wgp")
async def cb_pick_again(cb: CallbackQuery):
    if cb.message is None:
        await cb.answer()
        return
    if cb.from_user.id not in _KEYS:
        await cb.answer("Нажмите «Виджет» и войдите заново.", show_alert=True)
        return
    await cb.answer()
    await send_choice(cb.message.chat.id)
