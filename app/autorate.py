import asyncio
import html
import os
import time
from collections import deque
from datetime import datetime, timedelta

from app import db
from app.config import ADMIN_IDS, fernet, RATE_COUNT_PATH, RATE_LANG, RATE_LIST_PATH, RATE_POLL, RATE_SEND_PATH, RATE_WINDOW
from app.emojis import E_NEXT_CHECK, E_OFF, E_ON, E_STAR, E_SUBJECT, E_TEACHER
from app.journal import AuthError, clients, get_client
from app.logs import log
from app.sync import load_week
from app.timeutil import MSK, monday_of

DEBUG = os.getenv("RATE_DEBUG", "1") == "1"
NOTHING = "Оценивать нечего"
DEBUG_LOG: deque = deque(maxlen=60)
NET_LOG: deque = deque(maxlen=80)


def dlog(msg: str, *args):
    if not DEBUG:
        return
    line = msg % args if args else msg
    log.info("RATE-DEBUG %s", line)
    DEBUG_LOG.append(f"{datetime.now(MSK):%H:%M:%S} {line}")


def nlog(line: str):
    if not DEBUG:
        return
    log.info("RATE-NET %s", line)
    NET_LOG.append(f"{datetime.now(MSK):%H:%M:%S} {line}")


async def own_source(user_id: int):
    async with db.pool.acquire() as c:
        row = await c.fetchrow(
            "SELECT s.* FROM sources s JOIN auto_rate a ON a.login = s.login WHERE a.user_id=$1 AND s.ok", user_id
        )
        if row:
            return row
        return await c.fetchrow(
            "SELECT * FROM sources WHERE tg_user_id=$1 AND ok ORDER BY last_ok DESC NULLS LAST LIMIT 1", user_id
        )


async def set_login(user_id: int, login: str):
    async with db.pool.acquire() as c:
        await c.execute(
            """
            INSERT INTO auto_rate (user_id, login) VALUES ($1,$2)
            ON CONFLICT (user_id) DO UPDATE SET login=$2
            """,
            user_id, login,
        )


async def get_state(user_id: int):
    async with db.pool.acquire() as c:
        return await c.fetchrow("SELECT * FROM auto_rate WHERE user_id=$1", user_id)


async def is_dry(user_id: int) -> bool:
    if user_id not in ADMIN_IDS:
        return False
    st = await get_state(user_id)
    return False if st is None else bool(st["dry"])


async def set_dry(user_id: int, dry: bool):
    async with db.pool.acquire() as c:
        await c.execute(
            "INSERT INTO auto_rate (user_id, dry) VALUES ($1,$2) ON CONFLICT (user_id) DO UPDATE SET dry=$2",
            user_id, dry,
        )


async def set_enabled(user_id: int, on: bool):
    global PLAN_DAY
    PLAN_DAY = None
    async with db.pool.acquire() as c:
        await c.execute(
            """
            INSERT INTO auto_rate (user_id, enabled, last_poll) VALUES ($1,$2,NULL)
            ON CONFLICT (user_id) DO UPDATE SET enabled=$2, last_poll=NULL
            """,
            user_id, on,
        )


async def is_connected(user_id: int) -> bool:
    st = await get_state(user_id)
    return bool(st and st["login"] and await own_source(user_id))


async def remove_login(user_id: int):
    async with db.pool.acquire() as c:
        rows = await c.fetch("DELETE FROM sources WHERE tg_user_id=$1 RETURNING login", user_id)
        await c.execute("UPDATE auto_rate SET enabled=false, login=NULL WHERE user_id=$1", user_id)
    for r in rows:
        cl = clients.pop(r["login"], None)
        if cl:
            await cl.close()


_rate_locks: dict[int, asyncio.Lock] = {}


async def pending_count(cl, quiet: bool = False) -> int:
    t0 = time.monotonic()
    data = await cl.get(RATE_COUNT_PATH)
    n = int(data.get("lessonEvaluationPendingCount", 0)) if isinstance(data, dict) else 0
    if not quiet or n:
        nlog(f"[бот] GET {RATE_COUNT_PATH} → ждут оценки: {n} ({(time.monotonic() - t0) * 1000:.0f} мс)")
    return n


async def rate_now(user_id: int, quiet: bool = False) -> dict:
    lock = _rate_locks.setdefault(user_id, asyncio.Lock())
    async with lock:
        return await _rate_now(user_id, quiet)


def _find_keys(data) -> list[dict]:
    out, seen = [], set()

    def walk(v):
        if isinstance(v, dict):
            k = v.get("key")
            if isinstance(k, str) and k and k not in seen:
                seen.add(k)
                out.append(v)
            for x in v.values():
                walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)

    walk(data)
    return out


async def _rate_direct(cl, dry: bool, before: int) -> dict:
    hdrs = {"x-journal-lang": RATE_LANG} if RATE_LANG else None
    t0 = time.monotonic()
    try:
        data = await cl.get(RATE_LIST_PATH, headers=hdrs)
    except AuthError:
        raise
    except Exception as e:
        nlog(f"[прямой] GET {RATE_LIST_PATH} → ошибка {type(e).__name__}: {e}"[:200])
        return {"found": 0, "sent": 0, "errors": 1, "note": f"Не получил список пар: {type(e).__name__}: {e}"[:200]}
    items = _find_keys(data)
    nlog(f"[прямой] GET {RATE_LIST_PATH} → пар с ключом: {len(items)} ({(time.monotonic() - t0) * 1000:.0f} мс)")
    if not items:
        return {"found": 0, "sent": 0, "errors": 0,
                "note": f"Журнал ждёт оценок ({before}), но в списке пар ключей нет. Смотрите «Запросы»."}
    res = {"found": len(items), "sent": 0, "errors": 0}
    for it in items[:15]:
        body = {"key": it["key"], "markLesson": 5, "markTeach": 5, "commentLesson": "", "commentTeach": "",
                "tagsLesson": [], "tagsTeach": []}
        if dry:
            dlog("прямой, пробный: поставил бы 5 и 5 паре %s…", it["key"][:4])
            continue
        t1 = time.monotonic()
        try:
            r = await cl.post(RATE_SEND_PATH, body, headers=hdrs)
        except AuthError:
            raise
        except Exception as e:
            res["errors"] += 1
            nlog(f"[прямой] POST {RATE_SEND_PATH} → ошибка {type(e).__name__}: {e}"[:200])
            continue
        ok = isinstance(r, dict) and r.get("ok") is True
        nlog(f"[прямой] POST {RATE_SEND_PATH} → ok={ok} ({(time.monotonic() - t1) * 1000:.0f} мс)")
        res["sent" if ok else "errors"] += 1
        await asyncio.sleep(0.5)
    if not dry and res["errors"] and not res["sent"]:
        res["note"] = "Журнал не принял оценки. Смотрите «Запросы» и «Лог»."
    return res


async def _after(user_id: int, cl, res: dict, before: int, dry: bool):
    if not dry:
        try:
            after = await pending_count(cl)
            dlog("после оценки ожидают: %s (было %s)", after, before)
            if after >= before and res["sent"]:
                res["note"] = "Оценки отправлены, но журнал всё ещё видит неоценённые пары."
                res["err"] = True
        except Exception:
            dlog("не удалось перепроверить счётчик")
    if res["sent"]:
        async with db.pool.acquire() as c:
            await c.execute("UPDATE auto_rate SET sent = sent + $2 WHERE user_id=$1", user_id, res["sent"])


async def _rate_now(user_id: int, quiet: bool = False) -> dict:
    dry = await is_dry(user_id)
    res = {"found": 0, "sent": 0, "errors": 0, "dry": dry, "note": "", "err": False}
    if not quiet:
        dlog("проход для %s: dry=%s", user_id, dry)
    src = await own_source(user_id)
    if not src:
        res["note"] = "Нет вашего входа в журнал: укажите его в /rate."
        res["err"] = True
        dlog("стоп: нет входа")
        return res
    if not quiet:
        dlog("вход %s•••, группа %s", src["login"][:2], src["group_id"])
    cl = get_client(src["login"], fernet.decrypt(src["password_enc"].encode()).decode())
    try:
        before = await pending_count(cl, quiet)
    except AuthError:
        res["note"] = "Журнал не принял логин или пароль"
        res["err"] = True
        dlog("счётчик: AuthError")
        return res
    except Exception as e:
        res["errors"] += 1
        res["err"] = True
        res["note"] = f"Не получилось узнать, есть ли неоценённые пары: {type(e).__name__}: {e}"[:200]
        dlog("счётчик: %s", res["note"])
        log.exception("Авто-оценка: счётчик")
        return res
    if not quiet or before:
        dlog("ожидают оценки: %s%s", before, " (плановый опрос)" if quiet else "")
    res["found"] = before
    if before == 0:
        res["note"] = NOTHING
        return res
    try:
        direct = await _rate_direct(cl, dry, before)
    except AuthError:
        res["note"] = "Журнал не принял логин или пароль"
        res["err"] = True
        return res
    except Exception as e:
        log.exception("Авто-оценка: запросы")
        res["errors"] += 1
        res["err"] = True
        res["note"] = f"Ошибка: {type(e).__name__}: {e}"[:200]
        return res
    res.update(found=direct["found"], sent=direct["sent"], errors=direct["errors"], note=direct.get("note", ""))
    res["err"] = bool(direct["errors"] or (direct["note"] if "note" in direct else ""))
    if dry and direct["found"]:
        res["note"] = f"Нашёл пар на оценку: {direct['found']}. В боевом режиме поставлю 5 и 5."
    await _after(user_id, cl, res, before, dry)
    dlog("итог: %s", res)
    return res


PLAN: list[tuple[datetime, int]] = []
PLAN_DAY = None
PLAN_ENDS: dict[int, list[datetime]] = {}
DONE_UNTIL: dict[int, datetime] = {}


def jitter(uid: int) -> int:
    return uid % max(RATE_POLL, 1)


async def build_plan():
    global PLAN, PLAN_DAY, PLAN_ENDS
    now = datetime.now(MSK)
    today = now.date()
    async with db.pool.acquire() as c:
        users = [r["user_id"] for r in await c.fetch("SELECT user_id FROM auto_rate WHERE enabled")]
    plan: set[tuple[datetime, int]] = set()
    ends: dict[int, set[datetime]] = {}
    for uid in users:
        src = await own_source(uid)
        if not src:
            continue
        try:
            items = await load_week(src["group_id"], monday_of(today), refresh=True)
        except Exception:
            log.exception("Авто-оценка: не удалось получить расписание группы %s", src["group_id"])
            continue
        for it in items:
            if str(it.get("date", ""))[:10] != today.isoformat():
                continue
            try:
                h, m = str(it["endTime"]).split(":")[:2]
                end = datetime(today.year, today.month, today.day, int(h), int(m), tzinfo=MSK)
            except Exception:
                continue
            ends.setdefault(uid, set()).add(end)
            for k in range(0, RATE_WINDOW + 1, RATE_POLL):
                t = end + timedelta(seconds=k + jitter(uid))
                if t > now and t >= DONE_UNTIL.get(uid, now):
                    plan.add((t, uid))
        plan.add((now + timedelta(seconds=5 + uid % 30), uid))
    PLAN = sorted(plan)
    PLAN_ENDS = {u: sorted(v) for u, v in ends.items()}
    PLAN_DAY = today
    dlog("план на %s: опросов %s, концы пар %s", today, len(PLAN),
         {u: [t.strftime("%H:%M") for t in v] for u, v in PLAN_ENDS.items()})


def next_runs(user_id: int, n: int = 3) -> list[str]:
    return [t.strftime("%H:%M") for t, u in PLAN if u == user_id][:n]


def ends_today(user_id: int) -> str:
    now = datetime.now(MSK)
    return ", ".join(
        f"<b><s>{t:%H:%M}</s></b>" if t <= now else f"{t:%H:%M}"
        for t in PLAN_ENDS.get(user_id, [])
    )


async def _poll_one(uid: int, sem: asyncio.Semaphore):
    async with sem:
        try:
            st = await get_state(uid)
            if not st or not st["enabled"]:
                return
            r = await rate_now(uid, quiet=True)
            if r["sent"] and not r["errors"]:
                now = datetime.now(MSK)
                nxt = min((e for e in PLAN_ENDS.get(uid, []) if e > now), default=None)
                DONE_UNTIL[uid] = nxt or datetime.combine(now.date() + timedelta(days=1), datetime.min.time(), tzinfo=MSK)
                PLAN[:] = [e for e in PLAN if not (e[1] == uid and (nxt is None or e[0] < nxt))]
                dlog("оценка поставлена, опросы до %s отменены", nxt.strftime("%H:%M") if nxt else "конца дня")
        except Exception:
            log.exception("Ошибка авто-оценки (пользователь %s)", uid)


async def autorate_loop():
    sem = asyncio.Semaphore(5)
    while True:
        try:
            now = datetime.now(MSK)
            if PLAN_DAY != now.date():
                await build_plan()
            due = [e for e in PLAN if e[0] <= now]
            PLAN[:] = [e for e in PLAN if e[0] > now]
            await asyncio.gather(*(_poll_one(uid, sem) for uid in {u for _, u in due}))
        except Exception:
            log.exception("Ошибка авто-оценки")
        await asyncio.sleep(20)


async def status_text(user_id: int, note: str = "", note_html: str = "") -> str:
    st = await get_state(user_id)
    src = await own_source(user_id)
    on = bool(st and st["enabled"])
    login = f"<b>{html.escape(src['login'][:2])}•••</b>" if src else "<b>не указан</b>"
    lines = [
        f"{E_STAR} <b>Авто-оценка пар</b>",
        "Бот сам ставит 5 звёзд за ваши пары.\n",
        f"{E_ON if on else E_OFF} Состояние: <b>{'включена' if on else 'выключена'}</b>",
        f"{E_TEACHER} Логин: {login}",
    ]
    if user_id in ADMIN_IDS and await is_dry(user_id):
        lines.append("Режим: <b>пробный</b>, оценки не отправляются")
    if on:
        lines.append(f"{E_SUBJECT} Конец пар сегодня: " + (ends_today(user_id) or "нет пар"))
        nxt = next_runs(user_id, 1)
        if nxt:
            lines.append(f"{E_NEXT_CHECK} Следующая проверка: " + ", ".join(nxt))
    if st:
        lines.append(f"{E_STAR} Поставлено оценок: {st['sent']}")
    extra = note_html or (html.escape(note) if note else "")
    if extra:
        lines.append("\n" + extra)
    return "\n".join(lines)
