import hashlib
import html
from datetime import date, datetime, timedelta

from aiogram.types import InlineKeyboardButton as Btn, InlineKeyboardMarkup as Markup

from app import loader
from app.config import DAYS
from app.db import all_groups, get_binding, get_group, has_source
from app.emojis import E_CAL, E_FREE, E_WARN, ID_BELL, ID_HIDE, ID_NEXT, ID_PREV, ID_REFRESH
from app.journal import NoSource
from app.loader import bot
from app.logs import log
from app.render import end_minutes, exam_when, fmt_delta, lesson_block, render
from app.sync import load_exams, load_week
from app.timeutil import day_of, monday_of, MSK, today_msk


async def find_next(gid: int, now: datetime):
    today, nm = now.date(), now.hour * 60 + now.minute
    weeks: dict[date, list[dict]] = {}
    current = None
    for off in range(15):
        d = today + timedelta(days=off)
        mon = monday_of(d)
        if mon not in weeks:
            try:
                weeks[mon] = await load_week(gid, mon)
            except Exception:
                if off == 0:
                    raise
                break
        day_lessons = sorted(
            (it for it in weeks[mon] if it["date"] == d.isoformat()), key=lambda x: x["startMinutes"]
        )
        for it in day_lessons:
            if off == 0:
                if it["startMinutes"] <= nm < end_minutes(it):
                    current = it
                    continue
                if it["startMinutes"] <= nm:
                    continue
            return current, it, d
    return current, None, None


async def next_screen(chat_id: int):
    b = await get_binding(chat_id)
    if not b:
        return await menu_spec()
    g = await get_group(b["group_id"])
    now = datetime.now(MSK)
    kb = Markup(
        inline_keyboard=[
            [
                Btn(text="Обновить", icon_custom_emoji_id=ID_REFRESH, callback_data="nx"),
                Btn(text="Расписание", callback_data="d:0"),
            ],
            [Btn(text="Скрыть окно", icon_custom_emoji_id=ID_HIDE, style="danger", callback_data="x")],
        ]
    )
    try:
        current, it, d = await find_next(g["id"], now)
    except NoSource:
        return (
            f"<i>{html.escape(g['name'])}</i>\n\nДля этой группы пока нет данных. "
            "Староста или любой студент группы может подключить её.",
            Markup(
                inline_keyboard=[
                    [Btn(text="Подключить группу", url=starosta_url())],
                    [Btn(text="Группа", callback_data="st")],
                ]
            ),
        )
    except Exception:
        log.exception("Ошибка загрузки")
        return "Не удалось получить расписание. Попробуйте позже.", kb

    head = f"{E_CAL} <b>Следующая пара</b>"
    out = []
    if current:
        name = html.escape(current.get("subjectFallback") or current.get("subjectKey") or "—")
        out.append(f"Сейчас идёт: <b>{name}</b> до {current['endTime']}")
    if it is None:
        out.append(f"Ближайших занятий нет {E_FREE}")
    else:
        off = (d - now.date()).days
        if off == 0:
            when = f"через {fmt_delta(it['startMinutes'] - (now.hour * 60 + now.minute))}"
        elif off == 1:
            when = "завтра"
        else:
            when = f"{DAYS[d.weekday()]}, {d:%d.%m}"
        head += f" · {when}"
        out.append(lesson_block(it))
    return "\n".join([head, f"<i>{html.escape(g['name'])}</i>", ""] + out), kb


async def exams_screen(chat_id: int, refresh: bool = False):
    b = await get_binding(chat_id)
    if not b:
        return await menu_spec()
    g = await get_group(b["group_id"])
    kb = Markup(
        inline_keyboard=[
            [
                Btn(text="Обновить", icon_custom_emoji_id=ID_REFRESH, callback_data="ex:r"),
                Btn(text="Расписание", callback_data="d:0"),
            ],
            [Btn(text="Скрыть окно", icon_custom_emoji_id=ID_HIDE, style="danger", callback_data="x")],
        ]
    )
    head = f"{E_WARN} <b>Экзамены</b>\n<i>{html.escape(g['name'])}</i>\n"
    if not await has_source(g["id"]):
        return head + "\nДля этой группы нет подключённого старосты.", kb
    exams = await load_exams(g["id"], refresh)
    today = today_msk()
    rows = []
    for e in exams:
        try:
            d = date.fromisoformat(e["date"])
        except Exception:
            continue
        if d >= today:
            rows.append((d, e.get("spec") or "—"))
    rows.sort()
    if not rows:
        return head + f"\nНазначенных экзаменов нет {E_FREE}", kb
    lines = [
        f"{E_CAL} <b>{DAYS[d.weekday()]}, {d:%d.%m.%Y}</b> · {exam_when(d)}\n{html.escape(name)}"
        for d, name in rows
    ]
    return head + "\n" + "\n\n".join(lines), kb


def starosta_url() -> str:
    return f"https://t.me/{loader.BOT_USERNAME}?start=starosta"


def schedule_kb(offset: int, notify: bool) -> Markup:
    return Markup(
        inline_keyboard=[
            [
                Btn(text="Назад", icon_custom_emoji_id=ID_PREV, callback_data=f"d:{offset - 1}"),
                Btn(text="Сегодня", callback_data="d:0"),
                Btn(text="Вперёд", icon_custom_emoji_id=ID_NEXT, callback_data=f"d:{offset + 1}"),
            ],
            [
                Btn(text="Обновить", icon_custom_emoji_id=ID_REFRESH, callback_data=f"r:{offset}"),
                Btn(
                    text="Уведомления: вкл" if notify else "Уведомления: выкл",
                    icon_custom_emoji_id=ID_BELL,
                    callback_data=f"n:{offset}",
                ),
            ],
            [Btn(text="Экзамены", callback_data="ex"), Btn(text="Группа", callback_data="st")],
            [Btn(text="Виджет", callback_data="wg"), Btn(text="Авто-оценка", callback_data="ar")],
            [Btn(text="Скрыть окно", icon_custom_emoji_id=ID_HIDE, style="danger", callback_data="x")],
        ]
    )


async def screen(chat_id: int, offset: int = 0, refresh: bool = False):
    b = await get_binding(chat_id)
    if not b:
        return await menu_spec()
    g = await get_group(b["group_id"])
    d = day_of(offset)
    try:
        items = await load_week(g["id"], monday_of(d), refresh)
        exams = await load_exams(g["id"], refresh)
        text = render(items, d, g["name"], await has_source(g["id"]), exams)
    except NoSource:
        text = (
            f"<i>{html.escape(g['name'])}</i>\n\nДля этой группы пока нет данных. "
            "Староста или любой студент группы может подключить её."
        )
        return text, Markup(
            inline_keyboard=[
                [Btn(text="Подключить группу", url=starosta_url())],
                [Btn(text="Группа", callback_data="st")],
            ]
        )
    except Exception:
        log.exception("Ошибка загрузки")
        text = "Не удалось получить расписание. Попробуйте позже."
    return text, schedule_kb(offset, b["notify"])


def code(x: str) -> str:
    return hashlib.md5(x.encode()).hexdigest()[:6]


def num_key(s: str):
    try:
        return tuple(int(p) for p in s.split("/"))
    except ValueError:
        return (0,)


def grid(buttons: list[Btn], n: int = 2) -> list[list[Btn]]:
    return [buttons[i : i + n] for i in range(0, len(buttons), n)]


async def menu_spec():
    groups = await all_groups()
    specs = sorted({g["specialty"] for g in groups})
    rows = grid([Btn(text=s, callback_data=f"s:{code(s)}") for s in specs])
    rows.append([Btn(text="Подключить группу (староста)", url=starosta_url())])
    text = "Выберите направление:" if specs else "Пока нет подключённых групп. Староста может подключить свою."
    return text, Markup(inline_keyboard=rows)


async def menu_stream(sc: str):
    groups = await all_groups()
    spec = next((g["specialty"] for g in groups if code(g["specialty"]) == sc), None)
    if spec is None:
        return await menu_spec()
    streams = sorted({g["stream"] for g in groups if g["specialty"] == spec}, key=num_key, reverse=True)
    rows = grid([Btn(text=s, callback_data=f"t:{sc}:{code(s)}") for s in streams])
    rows.append([Btn(text="К направлениям", icon_custom_emoji_id=ID_PREV, callback_data="ps")])
    text = (
        f"Направление: <b>{html.escape(spec)}</b>\n"
        "Выберите свой поток.\n\n"
        "<i>Как читать номер потока, например <b>25/3</b>:\n"
        "• <b>25</b> — год поступления (2025);\n"
        "• <b>3</b> — номер вашей группы в потоке.</i>"
    )
    return text, Markup(inline_keyboard=rows)


async def menu_level(sc: str, tc: str, full: bool = False):
    groups = await all_groups()
    sel = [g for g in groups if code(g["specialty"]) == sc and code(g["stream"]) == tc]
    if not sel:
        return await menu_spec()
    spec, stream = sel[0]["specialty"], sel[0]["stream"]
    sel.sort(key=lambda g: num_key(g["level"] or ""))
    if full:
        rows = [[Btn(text=g["name"], callback_data=f"g:{g['id']}")] for g in sel]
        text = f"{html.escape(spec)} · {stream}\nВсе группы потока:"
    else:
        rows = grid([Btn(text=g["level"] or g["name"], callback_data=f"g:{g['id']}") for g in sel])
        rows.append([Btn(text="Не знаю курс", callback_data=f"u:{sc}:{tc}")])
        text = (
            f"{html.escape(spec)} · {stream}\n"
            "Выберите курс (например 9/2).\n\n"
            "<i>Поток <b>" + html.escape(stream) + "</b>: первая цифра — год поступления, "
            "вторая — номер группы в потоке.</i>"
        )
    rows.append([Btn(text="К потокам", icon_custom_emoji_id=ID_PREV, callback_data=f"s:{sc}")])
    return text, Markup(inline_keyboard=rows)


async def can_change(chat, user_id: int) -> bool:
    b = await get_binding(chat.id)
    if not b or chat.type == "private" or b["set_by"] == user_id:
        return True
    try:
        member = await bot.get_chat_member(chat.id, user_id)
        return member.status in ("creator", "administrator")
    except Exception:
        return False


async def settings_screen(chat_id: int):
    b = await get_binding(chat_id)
    g = await get_group(b["group_id"])
    active = await has_source(g["id"])
    state = "Расписание обновляется автоматически." if active else f"{E_WARN} Нет подключённого старосты: расписание не обновляется."
    text = f"<b>Группа:</b> {html.escape(g['name'])}\n{state}"
    kb = Markup(
        inline_keyboard=[
            [Btn(text="Сменить группу", callback_data="cg")],
            [Btn(text="Открыть в личных сообщениях", url=f"https://t.me/{loader.BOT_USERNAME}?start=g{g['id']}")],
            [Btn(text="Подключить группу (староста)", url=starosta_url())],
            [Btn(text="Назад", icon_custom_emoji_id=ID_PREV, callback_data="d:0")],
        ]
    )
    return text, kb
