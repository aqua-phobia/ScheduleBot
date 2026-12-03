import time

from aiogram import BaseMiddleware
from aiogram.types import Update

from app.db import touch_user
from app.logs import log


class UserTracker(BaseMiddleware):

    SEEN: dict[int, float] = {}
    EVERY = 600

    async def __call__(self, handler, event: Update, data):
        user = data.get("event_from_user")
        if user is not None and not user.is_bot:
            now = time.time()
            if now - self.SEEN.get(user.id, 0) > self.EVERY:
                self.SEEN[user.id] = now
                try:
                    await touch_user(user.id)
                except Exception:
                    log.warning("Учёт пользователя %s не удался", user.id, exc_info=True)
        return await handler(event, data)
