from datetime import date, datetime, timedelta, timezone

MSK = timezone(timedelta(hours=3))


def today_msk() -> date:
    return datetime.now(MSK).date()


def day_of(offset: int) -> date:
    return today_msk() + timedelta(days=offset)


def monday_of(d: date) -> date:
    return d - timedelta(days=d.weekday())


def hm(dt) -> str:
    return dt.astimezone(MSK).strftime("%d.%m %H:%M") if dt else "—"
