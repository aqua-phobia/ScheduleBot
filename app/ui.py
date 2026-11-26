from aiogram.exceptions import TelegramBadRequest
from aiogram.types import CallbackQuery, EphemeralMessageParameters, InlineKeyboardMarkup as Markup, Message

from app.loader import bot
from app.logs import log


async def send_screen(m: Message, text: str, kb: Markup):
    if m.chat.type in ("group", "supergroup"):
        await bot.send_message(
            m.chat.id, text, parse_mode="HTML", reply_markup=kb,
            ephemeral_message_parameters=EphemeralMessageParameters(receiver_user_id=m.from_user.id),
        )
    else:
        await m.answer(text, parse_mode="HTML", reply_markup=kb)


async def show(cb: CallbackQuery, text: str, kb: Markup):
    msg = cb.message
    eid = getattr(msg, "ephemeral_message_id", None)
    try:
        if eid:
            await bot.edit_ephemeral_message_text(
                chat_id=msg.chat.id, receiver_user_id=cb.from_user.id,
                ephemeral_message_id=eid, text=text, parse_mode="HTML", reply_markup=kb,
            )
        else:
            await msg.edit_text(text, parse_mode="HTML", reply_markup=kb)
    except TelegramBadRequest as e:
        if "not modified" not in str(e):
            raise


async def safe_delete(m: Message):
    if not m.message_id:
        return
    try:
        await m.delete()
    except Exception as e:
        log.warning("Не удалось удалить сообщение %s в чате %s: %s", m.message_id, m.chat.id, e)


async def hide_window(cb: CallbackQuery):
    msg = cb.message
    eid = getattr(msg, "ephemeral_message_id", None)
    if eid:
        try:
            await bot.delete_ephemeral_message(
                chat_id=msg.chat.id, receiver_user_id=cb.from_user.id, ephemeral_message_id=eid
            )
            return
        except Exception:
            log.warning("Не удалось удалить эфемерное сообщение", exc_info=True)
            try:
                await bot.edit_ephemeral_message_text(
                    chat_id=msg.chat.id, receiver_user_id=cb.from_user.id,
                    ephemeral_message_id=eid, text="Окно скрыто. Чтобы открыть снова: /s",
                    parse_mode="HTML", reply_markup=Markup(inline_keyboard=[]),
                )
            except Exception:
                pass
            return
    await safe_delete(msg)
