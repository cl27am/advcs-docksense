"""Fill a database with SYNTHETIC history so the app and model can be tried without the live feed.

    DOCKSENSE_DB=../data/demo.db python -m app.jobs.seed_demo

The numbers are made up (commuter-style patterns plus noise). Never mix this file with real data."""
from __future__ import annotations

import argparse
import datetime as dt
import time

import numpy as np

from .. import db
from ..collectors import calendar, gbfs

# 16 made-up stations on a grid around Midtown. Even = "home" stations (empty in the morning),
# odd = "work" stations (fill in the morning, empty in the evening).
STATIONS = [(f"demo-{i:02d}", f"Demo station {i}", 40.745 + (i // 4) * 0.004, -73.995 + (i % 4) * 0.005,
             19 + (i % 3) * 8) for i in range(16)]


def commute_curve(minute_of_day: np.ndarray, weekday: np.ndarray, work: bool) -> np.ndarray:
    """Target fill (0..1) through the day."""
    m = minute_of_day / 60
    morning = np.exp(-((m - 8.5) ** 2) / 1.5)
    evening = np.exp(-((m - 17.5) ** 2) / 2.0)
    swing = np.where(m < 13, np.clip((m - 7) / 3, 0, 1), 1 - np.clip((m - 16) / 3, 0, 1))
    weekday_mask = (weekday < 5).astype(float)
    base = 0.5 + (0.35 if work else -0.35) * swing * weekday_mask
    return np.clip(base + 0.05 * (morning - evening), 0.02, 0.98)


def seed(conn, days: int = 22, step_min: int = 5, seed_: int = 7, now: int | None = None) -> int:
    rng = np.random.default_rng(seed_)
    now = now or int(time.time())
    start = now - days * 86400
    start -= start % (step_min * 60)
    ts = np.arange(start, now, step_min * 60)
    local = [dt.datetime.fromtimestamp(t, dt.timezone(dt.timedelta(hours=-5))) for t in ts]
    mod = np.array([d.hour * 60 + d.minute for d in local])
    wd = np.array([d.weekday() for d in local])

    gbfs.save_info(conn, {s: {"name": n, "lat": la, "lon": lo, "capacity": c, "region_id": "demo"}
                          for s, n, la, lo, c in STATIONS}, now)
    rows, weather = [], []
    for i, (sid, _, _, _, cap) in enumerate(STATIONS):
        target = commute_curve(mod, wd, work=bool(i % 2)) * cap
        bikes = cap / 2
        prev = None
        for t, goal in zip(ts, target):
            bikes += 0.35 * (goal - bikes) + rng.normal(0, 0.8)
            if rng.random() < 0.004:           # a rebalancing truck
                bikes += rng.choice([-8, 8])
            b = int(np.clip(round(bikes), 0, cap - 1))
            disabled = 1
            docks = cap - b - disabled
            cur = (b, b // 3, docks, disabled, 0, 1, 1)
            if cur != prev:
                rows.append((sid, int(t), *cur, int(t) - 30))
                prev = cur
    for t in ts[::3]:
        h = dt.datetime.fromtimestamp(t).hour
        weather.append((int(t), 4 + 4 * np.sin((h - 9) / 24 * 2 * np.pi) + rng.normal(0, 1),
                        max(0.0, rng.normal(-0.5, 0.6)), max(0.0, rng.normal(-0.5, 0.6)), abs(rng.normal(12, 5)), 0.0))
    conn.executemany("INSERT OR IGNORE INTO status_log VALUES (?,?,?,?,?,?,?,?,?,?)", rows)
    conn.executemany("INSERT OR REPLACE INTO weather_log VALUES (?,?,?,?,?,?)", weather)
    conn.commit()
    calendar.fill_calendar(conn, dt.date.fromtimestamp(start) - dt.timedelta(days=1), days + 60)
    return len(rows)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=22)
    a = ap.parse_args()
    print("synthetic status rows:", seed(db.connect(), a.days))
