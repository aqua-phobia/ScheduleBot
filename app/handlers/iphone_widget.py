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
from app.journal import AuthError, JournalClient
from app.loader import bot
from app.logs import log
from app.ui import safe_delete

router = Router()


class WidgetLogin(StatesGroup):
    login = State()
    password = State()

CANCEL_KB = Markup(inline_keyboard=[[Btn(text="Отмена", callback_data="cancel")]])

CONSENT_TEXT = (
    "<b>Виджет для iPhone (Scriptable)</b>\n\n"
    "Чтобы виджет сам показывал расписание, сервер виджета должен входить в журнал за вас.\n\n"
    "1. Логин и пароль будут переданы на отдельный сервер виджета и сохранены там.\n"
    "2. Ваше сообщение с паролем бот сразу удалит из чата.\n"
    "3. Нужно установленное приложение Scriptable.\n\n"
    "Продолжить?"
)

SCRIPTABLE_URL = "https://apps.apple.com/app/id1405459188"

VERSIONS = {
    "1": ("Версия 1", "/api/widget/script"),
    "2": ("Версия 2", "/api/widget/script/v2"),
}

PREVIEW_PATH = Path(__file__).resolve().parent.parent / "assets" / "widget_preview.jpg"
_preview_file_id: str | None = None

CHOOSE_TEXT = (
    "<b>Выберите виджет</b>\n\n"
    "<b>Версия 1</b> - просто красивая тема.\n"
    "<b>Версия 2</b> - минималистичная тема.\n\n"
    "<i>Пример обеих версий на фото выше. Позже можно выбрать другую.</i>"
)

INSTALL_TEXT = (
    "<b>{title} готова</b>\n\n"
    "1. Установите <b>Scriptable</b>, если его ещё нет.\n"
    "2. Нажмите на файл → «Поделиться» → <b>Scriptable</b>.\n"
    "3. Нажмите текст снизу <b>Add to My Script</b>.\n"
    "4. Добавьте виджет Scriptable на экран и выберите этот скрипт.\n\n"
    "<i>В файле ваш личный ключ: отправляйте его только себе. "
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
            [Btn(text="Скачать Scriptable", url=SCRIPTABLE_URL)],
            [Btn(text="Отмена", callback_data="cancel")],
        ]),
    )


@router.message(Command("widget"), F.chat.type == "private")
async def cmd_widget(m: Message, state: FSMContext):
    await safe_delete(m)
    await begin_widget(m.chat.id, state)


@router.callback_query(F.data == "wg")
async def cb_widget(cb: CallbackQuery, state: FSMContext):
    if cb.message is None:
        await cb.answer("Отправьте /widget боту в личные сообщения", show_alert=True)
        return
    if cb.message.chat.type != "private":
        await cb.answer(
            "Виджет настраивается в личных сообщениях с ботом: откройте бота и отправьте /widget.",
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
    prompt = await bot.send_message(chat_id, "Введите логин от журнала.", reply_markup=CANCEL_KB)
    await state.update_data(prompt_id=prompt.message_id)
    await cb.answer()


@router.message(WidgetLogin.login, F.chat.type == "private", F.text)
async def got_login(m: Message, state: FSMContext):
    data = await state.get_data()
    await _del(m.chat.id, data.get("prompt_id"))
    await safe_delete(m)
    await state.set_state(WidgetLogin.password)
    prompt = await m.answer("Теперь введите пароль.", reply_markup=CANCEL_KB)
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


@router.message(WidgetLogin.password, F.chat.type == "private", F.text)
async def got_password(m: Message, state: FSMContext):
    data = await state.get_data()
    login = data.get("login", "")
    password = m.text
    await _del(m.chat.id, data.get("prompt_id"))
    await safe_delete(m)
    await state.clear()

    if not WIDGET_URL or not WIDGET_SECRET:
        await m.answer("Виджет пока не настроен на сервере.")
        return

    now = time.time()
    if now - _LAST.get(m.from_user.id, 0) < COOLDOWN:
        await m.answer("Слишком часто. Подождите немного и повторите.")
        return
    _LAST[m.from_user.id] = now

    status = await m.answer("Проверяю данные…")
    try:
        await _check_credentials(login, password)
    except AuthError:
        await status.edit_text(
            "Не удалось войти: проверьте логин и пароль.",
            reply_markup=Markup(inline_keyboard=[[Btn(text="Повторить", callback_data="wg")]]),
        )
        return
    except Exception:
        log.exception("Проверка входа для виджета")
        await status.edit_text("Журнал не отвечает. Попробуйте позже.")
        return

    try:
        key = await _create_key(m.from_user.id, login, password)
    except Exception:
        log.exception("Сервер виджета")
        await status.edit_text("Сервер виджета недоступен. Попробуйте позже.")
        return

    await status.delete()
    _KEYS[m.from_user.id] = key
    while len(_KEYS) > MAX_STORED:
        _KEYS.pop(next(iter(_KEYS)))
    await send_choice(m.chat.id)


def _scriptable_btn() -> Btn:
    return Btn(text="Скачать Scriptable", url=SCRIPTABLE_URL)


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
        await cb.answer("Время выбора истекло. Нажмите «Виджет» и пройдите вход заново.", show_alert=True)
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
            [Btn(text="Выбрать другую версию", callback_data="wgp")],
        ]),
    )


@router.callback_query(F.data == "wgp")
async def cb_pick_again(cb: CallbackQuery):
    if cb.message is None:
        await cb.answer()
        return
    if cb.from_user.id not in _KEYS:
        await cb.answer("Нажмите «Виджет» и пройдите вход заново.", show_alert=True)
        return
    await cb.answer()
    await send_choice(cb.message.chat.id)
