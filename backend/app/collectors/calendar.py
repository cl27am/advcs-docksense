"""Holidays are computed from the US federal rules. School days default to weekdays that are
not holidays; put NYC public school breaks in data/calendar_overrides.csv (date,is_school_day,event_note)
from the DOE calendar, since those dates change every year."""
from __future__ import annotations

import csv
import datetime as dt
import sqlite3
from functools import lru_cache

from .. import config


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> dt.date:
    d = dt.date(year, month, 1)
    d += dt.timedelta(days=(weekday - d.weekday()) % 7)
    return d + dt.timedelta(weeks=n - 1)


def _last_weekday(year: int, month: int, weekday: int) -> dt.date:
    d = dt.date(year, month + 1, 1) - dt.timedelta(days=1) if month < 12 else dt.date(year, 12, 31)
    return d - dt.timedelta(days=(d.weekday() - weekday) % 7)


@lru_cache(maxsize=None)
def federal_holidays(year: int) -> frozenset[dt.date]:
    MON, THU = 0, 3
    return frozenset({
        dt.date(year, 1, 1),
        _nth_weekday(year, 1, MON, 3),   # MLK Day
        _nth_weekday(year, 2, MON, 3),   # Presidents' Day
        _last_weekday(year, 5, MON),     # Memorial Day
        dt.date(year, 6, 19),
        dt.date(year, 7, 4),
        _nth_weekday(year, 9, MON, 1),   # Labor Day
        _nth_weekday(year, 10, MON, 2),  # Columbus / Indigenous Peoples' Day
        dt.date(year, 11, 11),
        _nth_weekday(year, 11, THU, 4),  # Thanksgiving
        dt.date(year, 12, 25),
    })


def load_overrides(path=None) -> dict[str, dict]:
    path = path or config.CALENDAR_OVERRIDES
    try:
        with open(path, newline="") as f:
            return {row["date"]: row for row in csv.DictReader(f)}
    except FileNotFoundError:
        return {}


def day_info(d: dt.date, overrides: dict[str, dict] | None = None) -> dict:
    holiday = d in federal_holidays(d.year)
    school = d.weekday() < 5 and not holiday
    note = ""
    row = (overrides or {}).get(d.isoformat())
    if row:
        if row.get("is_school_day") not in (None, ""):
            school = row["is_school_day"] in ("1", "true", "True")
        note = row.get("event_note") or ""
    return {"date": d.isoformat(), "is_holiday": int(holiday), "is_school_day": int(school), "event_note": note}


def fill_calendar(conn: sqlite3.Connection, start: dt.date, days: int = 400) -> None:
    overrides = load_overrides()
    rows = [day_info(start + dt.timedelta(days=i), overrides) for i in range(days)]
    conn.executemany("INSERT OR REPLACE INTO calendar VALUES (:date,:is_holiday,:is_school_day,:event_note)", rows)
    conn.commit()
