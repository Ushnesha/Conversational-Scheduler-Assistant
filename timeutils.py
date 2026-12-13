"""Small date/time helpers.

The LLM only ever sees and produces *local* times like "2026-12-17T14:00".
Everything that talks to cal.com goes through here, so UTC never leaks into
the conversation and the model never has to do timezone math.
"""
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

PARTS_OF_DAY = {
    "morning": (time(0), time(12)),
    "afternoon": (time(12), time(17)),
    "evening": (time(17), time(23, 59)),
}

def now_in(tz):
    return datetime.now(ZoneInfo(tz))


def parse_iso(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def to_local(value, tz):
    dt = parse_iso(value) if isinstance(value, str) else value
    return dt.astimezone(ZoneInfo(tz))

def parse_local(value, tz):
    dt = parse_iso(value.strip())
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=ZoneInfo(tz))
    return dt.astimezone(ZoneInfo(tz))


def to_utc_string(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def local_string(dt):
    return dt.strftime("%Y-%m-%dT%H:%M")

def clock(dt):
    return f"{dt.hour % 12 or 12}:{dt:%M} {dt:%p}"


def pretty(dt):
    return f"{dt:%a, %b} {dt.day} · {clock(dt)}"

def in_window(dt, part_of_day=None, after=None):
    if part_of_day in PARTS_OF_DAY:
        lo, hi = PARTS_OF_DAY[part_of_day]
        if not (lo <= dt.time() < hi):
            return False
    if after:
        if dt.time() < time.fromisoformat(after):
            return False
    return True


def date_cheatsheet(today, days=14):
    lines = []
    for i in range(days):
        d = today + timedelta(days=i)
        label = " (today)" if i == 0 else " (tomorrow)" if i == 1 else ""
        lines.append(f"- {d:%A} {d.isoformat()}{label}")
    return "\n".join(lines)


def as_date(value):
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        raise ValueError(f"'{value}' is not a date. Use YYYY-MM-DD, e.g. 2026-12-17.") from None