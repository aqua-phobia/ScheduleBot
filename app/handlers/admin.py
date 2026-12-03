import asyncio
import html
import time
from collections import Counter
from datetime import timedelta

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError, TelegramRetryAfter
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton as Btn, InlineKeyboardMarkup as Markup, Message

from app import autorate, db
from app.config import ADMIN_IDS, CHECK_INTERVAL
from app.emojis import ID_HIDE, ID_PREV, ID_REFRESH
from app.journal import clients
from app.loader import bot
from app.logs import ERR_LOG, log, START_TIME
from app.sync import check_once, LAST_CHECK, sync_lock, verify_sources
from app.timeutil import hm, monday_of, today_msk
from app.ui import safe_delete, show

router = Router()

ADMIN = (F.chat.type == "private") & (F.from_user.id.in_(ADMIN_IDS))


class Broadcast(StatesGroup):
    text = State()


def fmt_uptime(sec: float) -> str:
    d, rest = divmod(int(sec), 86400)
    h, rest = divmod(rest, 3600)
    m = rest // 60
    return (f"{d} д " if d else "") + (f"{h} ч " if h or d else "") + f"{m} мин"


def back_kb(*extra: Btn) -> Markup:
    row = list(extra) + [Btn(text="Назад", icon_custom_emoji_id=ID_PREV, callback_data="a:home")]
    return Markup(inline_keyboard=[row])


def admin_kb() -> Markup:
    return Markup(
        inline_keyboard=[
            [Btn(text="Группы", callback_data="a:groups"), Btn(text="Источники", callback_data="a:src")],
            [Btn(text="Статистика", callback_data="a:stats"), Btn(text="Ошибки", callback_data="a:err")],
            [Btn(text="Рассылка", callback_data="a:bc"), Btn(text="Авто-оценка (тест)", callback_data="a:ar")],
            [
                Btn(text="Синхронизировать", callback_data="a:sync"),
                Btn(text="Проверить входы", callback_data="a:verify"),
            ],
            [
                Btn(text="Проверить чаты", callback_data="a:chats"),
                Btn(text="Очистка базы", callback_data="a:clean"),
            ],
            [
                Btn(text="Обновить", icon_custom_emoji_id=ID_REFRESH, callback_data="a:home"),
                Btn(text="Скрыть окно", icon_custom_emoji_id=ID_HIDE, style="danger", callback_data="x"),
            ],
        ]
    )


async def source_counts() -> tuple[int, int]:
    async with db.pool.acquire() as c:
        r = await c.fetchrow("SELECT count(*) FILTER (WHERE ok) ok, count(*) FILTER (WHERE NOT ok) bad FROM sources")
    return r["ok"], r["bad"]


async def admin_home():
    async with db.pool.acquire() as c:
        chats = await c.fetchval("SELECT count(*) FROM bindings")
        notif = await c.fetchval("SELECT count(*) FROM bindings WHERE notify")
        groups = await c.fetchval("SELECT count(DISTINCT group_id) FROM bindings")
        weeks = await c.fetchval("SELECT count(*) FROM group_schedules")
        last = await c.fetchval("SELECT max(updated_at) FROM group_schedules")
    ok, bad = await source_counts()
    at, res = LAST_CHECK["at"], LAST_CHECK["res"]
    if at:
        check = (
            f"{hm(at)} МСК (групп {res['groups']}, изменений {res['changed']}, ошибок {res['errors']})\n"
            f"Следующая: ~{hm(at + timedelta(seconds=CHECK_INTERVAL))} МСК"
        )
    else:
        check = "с запуска ещё не было"
    text = (
        "<b>Админ-панель</b>\n\n"
        f"Чатов: <b>{chats}</b> (с уведомлениями: {notif})\n"
        f"Групп: <b>{groups}</b>\n"
        f"Источников: <b>{ok}</b> рабочих, {bad} сломанных\n"
        f"Недель в базе: <b>{weeks}</b>, обновлено {hm(last)}\n"
        f"Ошибок в журнале: <b>{len(ERR_LOG)}</b>\n\n"
        f"Проверка сайта: {check}\n"
        f"Работает: {fmt_uptime(time.time() - START_TIME)}"
    )
    return text, admin_kb()


async def admin_stats():
    async with db.pool.acquire() as c:
        total = await c.fetchval("SELECT count(*) FROM users")
        day = await c.fetchval("SELECT count(*) FROM users WHERE last_seen > now() - interval '1 day'")
        week = await c.fetchval("SELECT count(*) FROM users WHERE last_seen > now() - interval '7 days'")
        new_week = await c.fetchval("SELECT count(*) FROM users WHERE first_seen > now() - interval '7 days'")
        rows = await c.fetch(
            """
            SELECT version, count(*) users FROM (
                SELECT DISTINCT ON (user_id) user_id, version FROM widget_picks ORDER BY user_id, last_at DESC
            ) t GROUP BY version
            """
        )
    by_ver = {r["version"]: int(r["users"]) for r in rows}
    users_by = {v: by_ver.get(v, 0) for v in ("1", "2")}
    wg_users = sum(users_by.values())
    lines = [f"Версия {v}: <b>{users_by[v]}</b> чел." for v in ("1", "2")]
    if users_by["1"] == users_by["2"]:
        lead = "Пока поровну." if wg_users else "Пока никто не выбирал."
    else:
        lead = f"Чаще выбирают версию {'1' if users_by['1'] > users_by['2'] else '2'}."
    text = (
        "<b>Статистика</b>\n\n"
        f"Пользователей в боте: <b>{total}</b>\n"
        f"Новых за 7 дней: {new_week}\n"
        f"Были за сутки: {day}, за неделю: {week}\n\n"
        f"<b>Виджет для iPhone</b> (получили: {wg_users})\n"
        + "\n".join(lines)
        + f"\n{lead}\n\n"
        "<i>Пользователи считаются с обновления: старые взяты из подключённых чатов. "
        "Версии считаются с первого выбора после обновления. Каждый человек учтён один раз, по последней выбранной версии.</i>"
    )
    return text, back_kb()


async def admin_groups():
    async with db.pool.acquire() as c:
        rows = await c.fetch(
            """
            SELECT g.name, count(DISTINCT b.chat_id) chats, count(DISTINCT s.id) FILTER (WHERE s.ok) src
            FROM groups g JOIN bindings b ON b.group_id = g.id
            LEFT JOIN sources s ON s.group_id = g.id
            GROUP BY g.id, g.name ORDER BY chats DESC, g.name LIMIT 40
            """
        )
    if not rows:
        return "<b>Группы</b>\n\nПока ни один чат не выбрал группу.", back_kb()
    lines = [
        f"{html.escape(r['name'])} · чатов {r['chats']}" + ("" if r["src"] else " · <b>нет источника</b>")
        for r in rows
    ]
    return "<b>Группы</b>\n\n" + "\n".join(lines), back_kb()


async def admin_autorate(user_id: int, note: str = ""):
    st = await autorate.get_state(user_id)
    on = bool(st and st["enabled"])
    kb = Markup(inline_keyboard=[
        [Btn(text="Выключить" if on else "Включить", callback_data="a:artog"),
         Btn(text="Проверить сейчас", callback_data="a:arnow")],
        [Btn(text="Назад", icon_custom_emoji_id=ID_PREV, callback_data="a:home")],
    ])
    return await autorate.status_text(user_id, note), kb


DEAD_CHATS: list[int] = []


async def probe_chat(chat_id: int, bot_id: int) -> str:
    for attempt in range(2):
        try:
            if chat_id < 0:
                member = await bot.get_chat_member(chat_id, bot_id)
                return "dead" if member.status in ("left", "kicked") else "ok"
            await bot.get_chat(chat_id)
            return "ok"
        except TelegramRetryAfter as e:
            if attempt:
                return "unknown"
            await asyncio.sleep(e.retry_after + 1)
        except TelegramForbiddenError:
            return "dead"
        except TelegramBadRequest as e:
            msg = str(e).lower()
            return "dead" if "chat not found" in msg or "user not found" in msg else "unknown"
        except Exception:
            log.warning("Проверка чата %s не удалась", chat_id, exc_info=True)
            return "unknown"
    return "unknown"


async def check_chats() -> tuple[str, Markup]:
    async with db.pool.acquire() as c:
        rows = await c.fetch(
            "SELECT b.chat_id, g.name FROM bindings b JOIN groups g ON g.id = b.group_id ORDER BY b.chat_id"
        )
    bot_id = (await bot.me()).id
    ok = unknown = 0
    dead_by_group: Counter = Counter()
    DEAD_CHATS.clear()
    for r in rows:
        res = await probe_chat(r["chat_id"], bot_id)
        if res == "ok":
            ok += 1
        elif res == "dead":
            DEAD_CHATS.append(r["chat_id"])
            dead_by_group[r["name"]] += 1
        else:
            unknown += 1
        await asyncio.sleep(0.05)
    text = (
        "<b>Проверка чатов</b>\n\n"
        f"Всего чатов: {len(rows)}\n"
        f"Доступны: {ok}\n"
        f"Недоступны (бота удалили или чат не найден): {len(DEAD_CHATS)}"
    )
    if unknown:
        text += f"\nНе удалось проверить: {unknown}"
    if dead_by_group:
        text += "\n\n" + "\n".join(f"{html.escape(n)} · недоступно {k}" for n, k in dead_by_group.most_common(30))
    extra = [Btn(text="Удалить недоступные", style="danger", callback_data="a:chatsgo")] if DEAD_CHATS else []
    return text, back_kb(*extra)


async def admin_sources():
    async with db.pool.acquire() as c:
        rows = await c.fetch(
            "SELECT s.login, s.ok, s.last_ok, g.name FROM sources s JOIN groups g ON g.id=s.group_id "
            "ORDER BY s.ok, s.last_ok DESC NULLS LAST LIMIT 40"
        )
    if not rows:
        return "<b>Источники</b>\n\nИсточников нет.", back_kb()
    lines = [
        f"{'✅' if r['ok'] else '❌'} {html.escape(r['name'])} · {html.escape(r['login'][:2])}••• · {hm(r['last_ok'])}"
        for r in rows
    ]
    return "<b>Источники</b> (последний успешный вход, МСК)\n\n" + "\n".join(lines), back_kb()


def admin_errors():
    if not ERR_LOG:
        return "<b>Ошибки</b>\n\nС момента запуска ошибок не было.", back_kb()
    lines, size = [], 0
    for at, msg in reversed(ERR_LOG):
        line = f"{hm(at)} · {html.escape(msg[:200])}"
        if size + len(line) > 3300:
            break
        lines.append(line)
        size += len(line)
    return (
        f"<b>Ошибки</b> (последние {len(lines)} из {len(ERR_LOG)}, МСК)\n\n" + "\n\n".join(lines),
        back_kb(Btn(text="Очистить", callback_data="a:errclr")),
    )


async def clean_counts() -> tuple[int, int]:
    limit = monday_of(today_msk()) - timedelta(days=14)
    async with db.pool.acquire() as c:
        old = await c.fetchval("SELECT count(*) FROM group_schedules WHERE week_start < $1", limit)
        bad = await c.fetchval("SELECT count(*) FROM sources WHERE NOT ok")
    return old, bad


async def admin_cb(cb: CallbackQuery, arg: str, state: FSMContext) -> tuple[str | None, bool]:
    if cb.from_user.id not in ADMIN_IDS or cb.message.chat.type != "private":
        return "Нет доступа", True
    if arg not in ("bc", "bcgo"):
        await state.clear()

    if arg == "home":
        await show(cb, *await admin_home())
    elif arg == "ar":
        await show(cb, *await admin_autorate(cb.from_user.id))
    elif arg == "artog":
        st = await autorate.get_state(cb.from_user.id)
        await autorate.set_enabled(cb.from_user.id, not (st and st["enabled"]))
        await autorate.build_plan()
        await show(cb, *await admin_autorate(cb.from_user.id))
    elif arg == "arnow":
        await show(cb, "Смотрю, есть ли что оценивать…", Markup(inline_keyboard=[]))
        try:
            r = await autorate.rate_now(cb.from_user.id)
            note = r["note"] or (
                (f"Ждали оценки: {r['found']}, ничего не нажато (пробный режим)."
                 if r['dry'] else
                 f"Ждали оценки: {r['found']}, поставлено: {r['sent']}, ошибок: {r['errors']}."
                 + (f" Способ: {r['method']}." if r.get('method') else ""))
            )
        except Exception:
            log.exception("Ошибка авто-оценки")
            note = "Что-то сломалось, подробности в журнале ошибок."
        await show(cb, *await admin_autorate(cb.from_user.id, note))
    elif arg == "stats":
        await show(cb, *await admin_stats())
    elif arg == "groups":
        await show(cb, *await admin_groups())
    elif arg == "chats":
        await show(cb, "Проверяю чаты…", Markup(inline_keyboard=[]))
        try:
            await show(cb, *await check_chats())
        except Exception:
            log.exception("Ошибка проверки чатов")
            await show(cb, "Ошибка проверки, подробности в журнале ошибок.", back_kb())
    elif arg == "chatsgo":
        ids = list(DEAD_CHATS)
        if not ids:
            await show(cb, "Список устарел. Запустите проверку чатов заново.", back_kb())
        else:
            async with db.pool.acquire() as c:
                await c.execute("DELETE FROM bindings WHERE chat_id = ANY($1::bigint[])", ids)
            DEAD_CHATS.clear()
            await show(cb, f"<b>Готово.</b> Отвязано недоступных чатов: {len(ids)}.", back_kb())
    elif arg == "src":
        await show(cb, *await admin_sources())
    elif arg == "err":
        await show(cb, *admin_errors())
    elif arg == "errclr":
        ERR_LOG.clear()
        await show(cb, *admin_errors())
    elif arg == "sync":
        await show(cb, "Синхронизирую все группы…", Markup(inline_keyboard=[]))
        try:
            r = await check_once()
            text = f"<b>Готово.</b> Групп: {r['groups']}, изменилось недель: {r['changed']}, ошибок: {r['errors']}."
        except Exception:
            log.exception("Ошибка ручной синхронизации")
            text = "Ошибка синхронизации, подробности в журнале ошибок."
        await show(cb, text, back_kb())
    elif arg == "verify":
        await show(cb, "Проверяю входы старост…", Markup(inline_keyboard=[]))
        before = await source_counts()
        try:
            async with sync_lock:
                await verify_sources()
            ok, bad = await source_counts()
            text = (
                f"<b>Готово.</b> Рабочих источников: {ok} (было {before[0]}), "
                f"сломанных: {bad} (было {before[1]})."
            )
        except Exception:
            log.exception("Ошибка проверки входов")
            text = "Ошибка проверки, подробности в журнале ошибок."
        await show(cb, text, back_kb())
    elif arg == "bc":
        await state.set_state(Broadcast.text)
        await show(
            cb,
            "<b>Рассылка</b>\n\nОтправьте сообщение одним куском. Оно уйдёт во все чаты бота как есть: с форматированием, цитатами и кнопками. "
            "Перед отправкой будет предпросмотр.",
            Markup(inline_keyboard=[[Btn(text="Отмена", callback_data="a:home")]]),
        )
    elif arg == "bcgo":
        data = await state.get_data()
        await state.clear()
        src_chat, src_msg = data.get("src_chat"), data.get("src_msg")
        markup = Markup.model_validate(data["markup"]) if data.get("markup") else None
        if not src_msg:
            await show(cb, *await admin_home())
            return None, False
        await show(cb, "Отправляю…", Markup(inline_keyboard=[]))
        async with db.pool.acquire() as c:
            chats = [r["chat_id"] for r in await c.fetch("SELECT DISTINCT chat_id FROM bindings")]
        sent = failed = 0
        for chat_id in chats:
            try:
                await bot.copy_message(chat_id, src_chat, src_msg, reply_markup=markup)
                sent += 1
            except Exception:
                log.warning("Рассылка: не доставлено в чат %s", chat_id, exc_info=True)
                failed += 1
            await asyncio.sleep(0.05)
        await show(cb, f"<b>Рассылка завершена.</b> Доставлено: {sent}, не доставлено: {failed}.", back_kb())
    elif arg == "clean":
        old, bad = await clean_counts()
        if not old and not bad:
            await show(cb, "<b>Очистка базы</b>\n\nЧистить нечего.", back_kb())
        else:
            await show(
                cb,
                "<b>Очистка базы</b>\n\n"
                f"Старых недель расписания (старше 2 недель): <b>{old}</b>\n"
                f"Сломанных источников (с паролями): <b>{bad}</b>\n\n"
                "Удалить? Подключённые группы и чаты не затрагиваются. Старосте со сломанным входом "
                "придётся подключиться заново.",
                back_kb(Btn(text="Удалить", style="danger", callback_data="a:cleango")),
            )
    elif arg == "cleango":
        limit = monday_of(today_msk()) - timedelta(days=14)
        async with db.pool.acquire() as c:
            await c.execute("DELETE FROM group_schedules WHERE week_start < $1", limit)
            rows = await c.fetch("DELETE FROM sources WHERE NOT ok RETURNING login")
        for r in rows:
            cl = clients.pop(r["login"], None)
            if cl:
                await cl.close()
        await show(cb, "<b>Готово.</b> Старые недели и сломанные источники удалены.", back_kb())
    return None, False


@router.message(Command("admin"), ADMIN)
async def cmd_admin(m: Message, state: FSMContext):
    await state.clear()
    await safe_delete(m)
    text, kb = await admin_home()
    await m.answer(text, parse_mode="HTML", reply_markup=kb)


@router.message(Broadcast.text, ADMIN)
async def bc_text(m: Message, state: FSMContext):
    log.info("Рассылка: получено сообщение %s, тип %s", m.message_id, m.content_type)
    if m.text and len(m.text) > 3500:
        await m.answer("Слишком длинно, сократите до 3500 символов.")
        return
    markup = m.reply_markup.model_dump(mode="json", exclude_none=True) if m.reply_markup else None
    await state.update_data(src_chat=m.chat.id, src_msg=m.message_id, markup=markup)
    async with db.pool.acquire() as c:
        n = await c.fetchval("SELECT count(DISTINCT chat_id) FROM bindings")
    try:
        await bot.copy_message(
            m.chat.id, m.chat.id, m.message_id,
            reply_markup=Markup.model_validate(markup) if markup else None,
        )
    except Exception:
        log.exception("Рассылка: не удалось показать предпросмотр")
        await m.answer("Не удалось показать предпросмотр этого сообщения, подробности в журнале ошибок.")
        return
    await m.answer(
        f"<b>Предпросмотр выше.</b> Получателей: <b>{n}</b> чатов. Отправить?",
        parse_mode="HTML",
        reply_markup=Markup(
            inline_keyboard=[
                [Btn(text="Отправить", style="success", callback_data="a:bcgo"), Btn(text="Отмена", callback_data="a:home")]
            ]
        ),
    )
