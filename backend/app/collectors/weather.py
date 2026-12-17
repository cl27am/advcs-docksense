"""Open-Meteo weather: free, no key. One reading for the whole city every 15 minutes."""
from __future__ import annotations

import logging
import sqlite3
import threading
import time

import httpx

from .. import config

log = logging.getLogger(__name__)


def parse(payload: dict, now: int) -> tuple:
    cur = payload.get("current", {})
    hourly = payload.get("hourly", {})
    next_precip = (hourly.get("precipitation") or [None, None])[1]
    return (
        now,
        cur.get("temperature_2m"),
        cur.get("precipitation"),
        next_precip,
        cur.get("wind_speed_10m"),
        cur.get("snow_depth"),
    )


def fetch_once(conn: sqlite3.Connection, client: httpx.Client) -> None:
    r = client.get(config.WEATHER_URL, timeout=20, params={
        "latitude": config.WEATHER_LAT, "longitude": config.WEATHER_LON,
        "current": "temperature_2m,precipitation,wind_speed_10m,snow_depth",
        "hourly": "precipitation", "forecast_hours": 2, "timezone": "America/New_York",
    })
    r.raise_for_status()
    conn.execute("INSERT OR REPLACE INTO weather_log VALUES (?,?,?,?,?,?)", parse(r.json(), int(time.time())))
    conn.commit()


def run_forever(conn: sqlite3.Connection, stop: threading.Event | None = None) -> None:
    stop = stop or threading.Event()
    with httpx.Client() as client:
        while not stop.is_set():
            try:
                fetch_once(conn, client)
            except Exception as e:
                log.warning("weather fetch failed: %s", e)
            stop.wait(config.WEATHER_EVERY_S)
