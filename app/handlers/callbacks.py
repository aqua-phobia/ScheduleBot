import html

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton as Btn, InlineKeyboardMarkup as Markup

from app import db
from app.db import bind, get_binding, get_group
from app.handlers.admin import admin_cb
from app.handlers.login import ask_login, begin_login
from app.journal import clients
from app.loader import bot
from app.screens import can_change, exams_screen, menu_level, menu_spec, menu_stream, next_screen, screen, settings_screen
from app.ui import hide_window, show

router = Router()


@router.callback_query(F.data)
async def on_cb(cb: CallbackQuery, state: FSMContext):
    if cb.message is None:
        await cb.answer("Отправьте /s заново", show_alert=True)
        return
    chat = cb.message.chat
    action, _, arg = cb.data.partition(":")
    answer_text = None
    alert = False

    if action in ("d", "r", "n"):
        offset = int(arg)
        if action == "n":
            async with db.pool.acquire() as c:
                await c.execute("UPDATE bindings SET notify = NOT notify WHERE chat_id=$1", chat.id)
        text, kb = await screen(chat.id, offset, refresh=(action == "r"))
        await show(cb, text, kb)
    elif action == "a":
        answer_text, alert = await admin_cb(cb, arg, state)
    elif action == "ex":
        await show(cb, *await exams_screen(chat.id, refresh=(arg == "r")))
    elif action == "nx":
        await show(cb, *await next_screen(chat.id))
    elif action == "x":
        await hide_window(cb)
    elif action == "ps":
        await show(cb, *await menu_spec())
    elif action == "s":
        await show(cb, *await menu_stream(arg))
    elif action == "t":
        sc, tc = arg.split(":")
        await show(cb, *await menu_level(sc, tc))
    elif action == "u":
        sc, tc = arg.split(":")
        await show(cb, *await menu_level(sc, tc, full=True))
    elif action == "g":
        gid = int(arg)
        b = await get_binding(chat.id)
        g = await get_group(gid)
        if g is None:
            await show(cb, *await menu_spec())
        elif b and b["group_id"] == gid:
            await show(cb, *await screen(chat.id))
        elif b:
            if not await can_change(chat, cb.from_user.id):
                answer_text, alert = "Менять группу могут админы чата и тот, кто её выбрал.", True
            else:
                await show(
                    cb,
                    f"Сменить группу на <b>{html.escape(g['name'])}</b>?\nДругие чаты не изменятся.",
                    Markup(inline_keyboard=[[
                        Btn(text="Да", callback_data=f"y:{gid}"),
                        Btn(text="Нет", callback_data="d:0"),
                    ]]),
                )
        else:
            await bind(chat.id, gid, cb.from_user.id)
            if chat.type != "private":
                await bot.send_message(
                    chat.id, f"Группа этого чата: <b>{html.escape(g['name'])}</b>", parse_mode="HTML"
                )
            await show(cb, *await screen(chat.id))
    elif action == "y":
        gid = int(arg)
        g = await get_group(gid)
        if g and await can_change(chat, cb.from_user.id):
            await bind(chat.id, gid, cb.from_user.id)
            if chat.type != "private":
                await bot.send_message(
                    chat.id, f"Группа этого чата изменена: <b>{html.escape(g['name'])}</b>",
                    parse_mode="HTML",
                )
            await show(cb, *await screen(chat.id))
        else:
            answer_text, alert = "Менять группу могут админы чата и тот, кто её выбрал.", True
    elif action == "cg":
        if await can_change(chat, cb.from_user.id):
            await show(cb, *await menu_spec())
        else:
            answer_text, alert = "Менять группу могут админы чата и тот, кто её выбрал.", True
    elif action == "st":
        if await get_binding(chat.id):
            await show(cb, *await settings_screen(chat.id))
        else:
            await show(cb, *await menu_spec())
    elif action == "sv":
        if chat.type == "private":
            await begin_login(chat.id, state)
        else:
            answer_text, alert = "Подключать группу нужно в личных сообщениях с ботом.", True
    elif action == "ok":
        if chat.type == "private":
            await show(cb, "Согласие получено.", Markup(inline_keyboard=[]))
            await ask_login(chat.id, state)
    elif action == "cancel":
        await state.clear()
        await show(cb, "Отменено.", Markup(inline_keyboard=[]))
    elif action == "lo":
        async with db.pool.acquire() as c:
            rows = await c.fetch("DELETE FROM sources WHERE tg_user_id=$1 RETURNING login", cb.from_user.id)
        for r in rows:
            cl = clients.pop(r["login"], None)
            if cl:
                await cl.close()
        await show(cb, "Пароль удалён. Сохранённое расписание останется.", Markup(inline_keyboard=[]))
    await cb.answer(answer_text, show_alert=alert)
