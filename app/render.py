import html
from datetime import date

from app.config import DAYS
from app.emojis import E_CAL, E_FREE, E_ROOM, E_SUBJECT, E_TEACHER, E_WARN, NUM
from app.timeutil import today_msk


def lesson_block(it: dict) -> str:
    block = [
        f"{NUM.get(it['lesson'], str(it['lesson']))} <b>{it['startTime']}–{it['endTime']}</b>",
        f"{E_SUBJECT} <b>{html.escape(it.get('subjectFallback') or it.get('subjectKey') or '—')}</b>",
    ]
    info = []
    if it.get("teacher"):
        info.append(f"{E_TEACHER} {html.escape(it['teacher'])}")
    if it.get("room"):
        info.append(f"{E_ROOM} {html.escape(it['room'])}")
    if info:
        block.append("   ".join(info))
    return "\n".join(block)


def render(items: list[dict], d: date, group_name: str, active: bool, exams: list[dict] | None = None) -> str:
    mark = " · <b>сегодня</b>" if d == today_msk() else ""
    head = f"{E_CAL} <b>{DAYS[d.weekday()]}, {d:%d.%m.%Y}</b>{mark}\n<i>{html.escape(group_name)}</i>"
    if not active:
        head += f"\n{E_WARN} Расписание не обновляется: нет подключённого старосты"
    exam_lines = [
        f"{E_WARN} <b>Экзамен:</b> {html.escape(e.get('spec') or '—')}"
        for e in (exams or [])
        if e.get("date") == d.isoformat()
    ]
    lessons = sorted(
        (it for it in items if it["date"] == d.isoformat()), key=lambda x: x["startMinutes"]
    )
    if not lessons:
        mid = ("\n\n" + "\n".join(exam_lines)) if exam_lines else ""
        return head + mid + f"\n\nЗанятий нет {E_FREE}"
    out = [head]
    if exam_lines:
        out.append("\n".join(exam_lines))
    out.append(f"Пар: <b>{len(lessons)}</b>")
    for it in lessons:
        out.append(lesson_block(it))
    return "\n\n".join(out)


def end_minutes(it: dict) -> int:
    if it.get("endMinutes") is not None:
        return int(it["endMinutes"])
    try:
        h, m = str(it["endTime"]).split(":")[:2]
        return int(h) * 60 + int(m)
    except Exception:
        return int(it["startMinutes"]) + 90


def fmt_delta(minutes: int) -> str:
    h, m = divmod(max(minutes, 1), 60)
    if not h:
        return f"{m} мин"
    return f"{h} ч {m} мин" if m else f"{h} ч"


def exam_when(d: date) -> str:
    n = (d - today_msk()).days
    if n == 0:
        return "сегодня"
    if n == 1:
        return "завтра"
    return f"через {n} дн."
