import asyncio
import hashlib
import html
import json
import time
from datetime import date, datetime, timedelta, timezone

from aiogram.types import InlineKeyboardButton as Btn, InlineKeyboardMarkup as Markup

from app import db
from app.config import CHECK_INTERVAL, EXAMS_TTL, fernet, REFRESH_COOLDOWN
from app.db import upsert_group
from app.emojis import E_WARN
from app.journal import AuthError, clients, get_client, JournalClient, NoSource
from app.loader import bot
from app.logs import log
from app.timeutil import day_of, monday_of, MSK


async def register_source(login: str, password: str, tg_user_id: int | None) -> tuple[int, str]:
    cl = JournalClient(login, password)
    try:
        info = (await cl.get("/api/dashboard/user-info"))["user"]
    except Exception:
        await cl.close()
        raise
    gid, name = int(info["currentGroupId"]), info["groupName"]
    async with db.pool.acquire() as c:
        await upsert_group(c, gid, name)
        await c.execute(
            """
            INSERT INTO sources (group_id, tg_user_id, login, password_enc, ok, last_ok)
            VALUES ($1,$2,$3,$4,true,now())
            ON CONFLICT (login) DO UPDATE SET group_id=EXCLUDED.group_id,
                tg_user_id=COALESCE(EXCLUDED.tg_user_id, sources.tg_user_id),
                password_enc=EXCLUDED.password_enc, ok=true, last_ok=now()
            """,
            gid, tg_user_id, login, fernet.encrypt(password.encode()).decode(),
        )
    old = clients.pop(login, None)
    if old:
        await old.close()
    clients[login] = cl
    return gid, name

HASH_FIELDS = ("date", "lesson", "startTime", "endTime", "subjectFallback", "subjectKey", "teacher", "room")


def make_hash(items: list[dict]) -> str:
    norm = sorted(
        (tuple(str(it.get(f) or "").strip() for f in HASH_FIELDS) for it in items)
    )
    return hashlib.sha256(json.dumps(norm, ensure_ascii=False).encode()).hexdigest()


async def tell(user_id: int | None, text: str, kb: Markup | None = None):
    if not user_id:
        return
    try:
        await bot.send_message(user_id, text, parse_mode="HTML", reply_markup=kb)
    except Exception:
        log.warning("Не отправлено %s", user_id)


async def mark_broken(row):
    async with db.pool.acquire() as c:
        await c.execute("UPDATE sources SET ok=false WHERE id=$1", row["id"])
    await tell(
        row["tg_user_id"],
        f"{E_WARN} Не удалось войти на сайт с сохранённым логином. Возможно, пароль изменился. "
        "Подключите группу заново.",
        Markup(inline_keyboard=[[Btn(text="Подключить заново", callback_data="sv")]]),
    )


async def fetch_group_json(gid: int, path: str) -> dict:
    async with db.pool.acquire() as c:
        rows = await c.fetch(
            "SELECT * FROM sources WHERE group_id=$1 AND ok ORDER BY last_ok DESC NULLS LAST", gid
        )
    if not rows:
        raise NoSource
    last_exc: Exception | None = None
    for row in rows:
        cl = get_client(row["login"], fernet.decrypt(row["password_enc"].encode()).decode())
        try:
            data = await cl.get(path)
        except AuthError:
            await mark_broken(row)
            continue
        except Exception as e:
            last_exc = e
            continue
        async with db.pool.acquire() as c:
            await c.execute("UPDATE sources SET last_ok=now() WHERE id=$1", row["id"])
        return data
    raise last_exc or NoSource


async def fetch_group_week(gid: int, monday: date) -> list[dict]:
    path = (
        f"/api/dashboard/schedule?scope=week&dateStart={monday.isoformat()}"
        f"&dateEnd={(monday + timedelta(days=6)).isoformat()}"
    )
    return (await fetch_group_json(gid, path)).get("items", [])


async def sync_group_week(gid: int, monday: date) -> tuple[list[dict], bool, bool]:
    items = await fetch_group_week(gid, monday)
    h = make_hash(items)
    async with db.pool.acquire() as c:
        row = await c.fetchrow(
            "SELECT hash, data FROM group_schedules WHERE group_id=$1 AND week_start=$2", gid, monday
        )
        existed = row is not None
        old_items: list[dict] = []
        if existed:
            raw = row["data"]
            old_items = json.loads(raw) if isinstance(raw, str) else raw
        changed = (not existed) or make_hash(old_items) != h

        if changed and existed and old_items and not items:
            log.warning("Пустое расписание от сайта для группы %s, неделя %s — игнорирую", gid, monday)
            return old_items, False, True

        if changed or (existed and row["hash"] != h):
            await c.execute(
                """
                INSERT INTO group_schedules (group_id, week_start, hash, data) VALUES ($1,$2,$3,$4)
                ON CONFLICT (group_id, week_start) DO UPDATE
                SET hash=EXCLUDED.hash, data=EXCLUDED.data, updated_at=now()
                """,
                gid, monday, h, json.dumps(items, ensure_ascii=False),
            )
    return items, changed, existed


async def cached_week(gid: int, monday: date):
    async with db.pool.acquire() as c:
        raw = await c.fetchval(
            "SELECT data FROM group_schedules WHERE group_id=$1 AND week_start=$2", gid, monday
        )
    if raw is None:
        return None
    return json.loads(raw) if isinstance(raw, str) else raw

last_refresh: dict[int, float] = {}


async def load_week(gid: int, monday: date, refresh: bool = False) -> list[dict]:
    if refresh and time.time() - last_refresh.get(gid, 0) < REFRESH_COOLDOWN:
        refresh = False
    cached = await cached_week(gid, monday)
    if cached is not None and not refresh:
        return cached
    if refresh:
        last_refresh[gid] = time.time()
    try:
        return (await sync_group_week(gid, monday))[0]
    except Exception:
        if cached is not None:
            return cached
        raise


async def sync_group_exams(gid: int) -> list[dict]:
    data = await fetch_group_json(gid, "/api/dashboard/home/future-exams")
    items = data.get("items", []) if isinstance(data, dict) else []
    async with db.pool.acquire() as c:
        await c.execute(
            """
            INSERT INTO group_exams (group_id, data) VALUES ($1,$2)
            ON CONFLICT (group_id) DO UPDATE SET data=EXCLUDED.data, updated_at=now()
            """,
            gid, json.dumps(items, ensure_ascii=False),
        )
    return items


async def load_exams(gid: int, refresh: bool = False) -> list[dict]:
    async with db.pool.acquire() as c:
        row = await c.fetchrow("SELECT data, updated_at FROM group_exams WHERE group_id=$1", gid)
    cached = None
    fresh = False
    if row:
        raw = row["data"]
        cached = json.loads(raw) if isinstance(raw, str) else raw
        fresh = (datetime.now(timezone.utc) - row["updated_at"]).total_seconds() < EXAMS_TTL
    if cached is not None and fresh and not refresh:
        return cached
    try:
        return await sync_group_exams(gid)
    except Exception:
        log.warning("Не удалось получить экзамены группы %s", gid)
        return cached or []


async def verify_sources():
    async with db.pool.acquire() as c:
        rows = await c.fetch("SELECT * FROM sources WHERE ok")
    for row in rows:
        cl = get_client(row["login"], fernet.decrypt(row["password_enc"].encode()).decode())
        try:
            info = (await cl.get("/api/dashboard/user-info"))["user"]
        except AuthError:
            await mark_broken(row)
            continue
        except Exception:
            log.exception("Проверка входа %s", row["login"])
            continue
        gid, name = int(info["currentGroupId"]), info["groupName"]
        async with db.pool.acquire() as c:
            await upsert_group(c, gid, name)
            if gid != row["group_id"]:
                await c.execute("UPDATE sources SET group_id=$1 WHERE id=$2", gid, row["id"])
        if gid != row["group_id"]:
            await tell(
                row["tg_user_id"],
                f"Ваша группа на сайте изменилась: <b>{html.escape(name)}</b>.\n"
                "Расписание теперь берётся для неё. Старая группа сохранит последнее расписание.",
            )


async def notify_group(gid: int, monday: date):
    async with db.pool.acquire() as c:
        chats = [r["chat_id"] for r in await c.fetch(
            "SELECT chat_id FROM bindings WHERE group_id=$1 AND notify", gid)]
    kb = Markup(inline_keyboard=[[Btn(text="Показать", callback_data="d:0")]])
    for chat_id in chats:
        await tell(chat_id, f"{E_WARN} Расписание на неделю с {monday:%d.%m} изменилось.", kb)

sync_lock = asyncio.Lock()

LAST_CHECK: dict = {"at": None, "res": None}


async def check_once() -> dict:
    res = {"groups": 0, "changed": 0, "errors": 0}
    async with sync_lock:
        await verify_sources()
        async with db.pool.acquire() as c:
            gids = [r["group_id"] for r in await c.fetch("SELECT DISTINCT group_id FROM sources WHERE ok")]
        res["groups"] = len(gids)
        for gid in gids:
            for w in (0, 1):
                monday = monday_of(day_of(7 * w))
                try:
                    _, changed, existed = await sync_group_week(gid, monday)
                    if changed and existed:
                        res["changed"] += 1
                        await notify_group(gid, monday)
                except Exception:
                    res["errors"] += 1
                    log.exception("Ошибка проверки группы %s, неделя %s", gid, monday)
            try:
                await sync_group_exams(gid)
            except Exception:
                res["errors"] += 1
                log.exception("Ошибка загрузки экзаменов группы %s", gid)
    LAST_CHECK.update(at=datetime.now(MSK), res=res)
    return res


async def checker():
    while True:
        try:
            await check_once()
        except Exception:
            log.exception("Ошибка проверки")
        await asyncio.sleep(CHECK_INTERVAL)
