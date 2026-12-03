import asyncio

from aiogram.types import BotCommand, BotCommandScopeAllGroupChats, BotCommandScopeAllPrivateChats, BotCommandScopeChat

from app import db, loader
from app.autorate import autorate_loop
from app.handlers import admin, callbacks, commands, iphone_widget, login, rate
from app.config import ADMIN_IDS, SEED_LOGIN, SEED_PASSWORD
from app.loader import bot, dp
from app.logs import log
from app.sync import checker, register_source
from app.widget import UserTracker, WidgetUpdates


async def main():
    await db.init_db()
    loader.BOT_USERNAME = (await bot.get_me()).username
    if SEED_LOGIN and SEED_PASSWORD:
        try:
            await register_source(SEED_LOGIN, SEED_PASSWORD, None)
        except Exception:
            log.exception("Не удалось подключить вход из .env")
    await bot.set_my_commands(
        [
            BotCommand(command="n", description="Следующая пара", is_ephemeral=True),
            BotCommand(command="s", description="Расписание", is_ephemeral=True),
        ],
        scope=BotCommandScopeAllGroupChats(),
    )
    await bot.set_my_commands(
        [
            BotCommand(command="n", description="Следующая пара"),
            BotCommand(command="s", description="Расписание"),
            BotCommand(command="widget", description="Виджет для iPhone"),
            BotCommand(command="rate", description="Авто-оценка пар"),
        ],
        scope=BotCommandScopeAllPrivateChats(),
    )
    for admin_id in ADMIN_IDS:
        try:
            await bot.set_my_commands(
                [
                    BotCommand(command="n", description="Следующая пара"),
                    BotCommand(command="s", description="Расписание"),
                    BotCommand(command="widget", description="Виджет для iPhone"),
                    BotCommand(command="admin", description="Админ-панель"),
                    BotCommand(command="rate", description="Авто-оценка пар"),
                ],
                scope=BotCommandScopeChat(chat_id=admin_id),
            )
        except Exception:
            log.warning("Не удалось выставить команды админу %s", admin_id)

    dp.update.outer_middleware(WidgetUpdates())
    dp.update.outer_middleware(UserTracker())
    dp.include_router(login.router)
    dp.include_router(iphone_widget.router)
    dp.include_router(rate.router)
    dp.include_router(commands.router)
    dp.include_router(callbacks.router)
    dp.include_router(admin.router)

    asyncio.create_task(checker())
    asyncio.create_task(autorate_loop())
    await dp.start_polling(bot, allowed_updates=["message", "callback_query", "widget_query", "shared_widget_query"])


def run():
    asyncio.run(main())
