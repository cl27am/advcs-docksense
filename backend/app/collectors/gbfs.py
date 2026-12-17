"""Citi Bike GBFS collector.

The feed's own ttl is 60 s and station_status is about 1 MB, so we fetch it once per ttl,
keep the latest snapshot in memory for the API, and write a row to status_log only when a
station's counts change (about a third of the rows of logging every station every minute).
"""
from __future__ import annotations

import hashlib
import logging
import sqlite3
import threading
import time
from dataclasses import dataclass, field

import httpx

from .. import config

log = logging.getLogger(__name__)

TRACKED = ("bikes", "ebikes", "docks", "bikes_disabled", "docks_disabled", "is_renting", "is_returning")


@dataclass
class Snapshot:
    """Latest feed state, shared by the collector and the API."""
    last_updated: int = 0
    ttl: int = 60
    status: dict[str, dict] = field(default_factory=dict)    # station_id -> counts
    stations: dict[str, dict] = field(default_factory=dict)  # station_id -> name, lat, lon, capacity
    lock: threading.Lock = field(default_factory=threading.Lock)

    @property
    def etag(self) -> str:
        return hashlib.sha1(str(self.last_updated).encode()).hexdigest()[:16]


SNAPSHOT = Snapshot()


def parse_status(payload: dict) -> tuple[int, int, dict[str, dict]]:
    out = {}
    for s in payload["data"]["stations"]:
        out[s["station_id"]] = {
            "bikes": s.get("num_bikes_available", 0),
            "ebikes": s.get("num_ebikes_available", 0),
            "docks": s.get("num_docks_available", 0),
            "bikes_disabled": s.get("num_bikes_disabled", 0),
            "docks_disabled": s.get("num_docks_disabled", 0),
            "is_renting": int(s.get("is_renting", 0)),
            "is_returning": int(s.get("is_returning", 0)),
            "last_reported": s.get("last_reported", 0),
        }
    return payload["last_updated"], payload.get("ttl", 60), out


def parse_info(payload: dict) -> dict[str, dict]:
    return {
        s["station_id"]: {
            "name": s.get("name"), "lat": s["lat"], "lon": s["lon"],
            "capacity": s.get("capacity", 0), "region_id": s.get("region_id"),
        }
        for s in payload["data"]["stations"]
    }


def save_info(conn: sqlite3.Connection, info: dict[str, dict], now: int) -> None:
    conn.executemany(
        "INSERT INTO stations VALUES (?,?,?,?,?,?,?) ON CONFLICT(station_id) DO UPDATE SET "
        "name=excluded.name, lat=excluded.lat, lon=excluded.lon, capacity=excluded.capacity, "
        "region_id=excluded.region_id, updated_at=excluded.updated_at",
        [(sid, v["name"], v["lat"], v["lon"], v["capacity"], v["region_id"], now) for sid, v in info.items()],
    )
    conn.commit()


def load_info(conn: sqlite3.Connection) -> dict[str, dict]:
    rows = conn.execute("SELECT station_id, name, lat, lon, capacity, region_id FROM stations").fetchall()
    return {r["station_id"]: dict(r) for r in rows}


def last_logged(conn: sqlite3.Connection) -> dict[str, dict]:
    """Most recent logged counts per station, so a restart does not re-log unchanged stations."""
    rows = conn.execute(
        "SELECT s.* FROM status_log s JOIN (SELECT station_id, MAX(ts) ts FROM status_log GROUP BY station_id) m "
        "USING (station_id, ts)"
    ).fetchall()
    return {r["station_id"]: dict(r) for r in rows}


def ingest_status(conn: sqlite3.Connection, payload: dict, snapshot: Snapshot = SNAPSHOT) -> int:
    """Update the snapshot and log changed stations. Returns the number of rows written."""
    last_updated, ttl, status = parse_status(payload)
    with snapshot.lock:
        previous = snapshot.status or last_logged(conn)
        if last_updated <= snapshot.last_updated:
            return 0
        rows = []
        for sid, cur in status.items():
            prev = previous.get(sid)
            if prev is None or any(prev.get(k) != cur[k] for k in TRACKED):
                rows.append((sid, last_updated, *(cur[k] for k in TRACKED[:5]),
                             cur["is_renting"], cur["is_returning"], cur["last_reported"]))
        conn.executemany("INSERT OR IGNORE INTO status_log VALUES (?,?,?,?,?,?,?,?,?,?)", rows)
        conn.commit()
        snapshot.last_updated, snapshot.ttl, snapshot.status = last_updated, ttl, status
    return len(rows)


def fetch(client: httpx.Client, url: str) -> dict:
    r = client.get(url, timeout=20)
    r.raise_for_status()
    return r.json()


def refresh_info(conn: sqlite3.Connection, client: httpx.Client, snapshot: Snapshot = SNAPSHOT) -> None:
    info = parse_info(fetch(client, config.STATION_INFO_URL))
    save_info(conn, info, int(time.time()))
    with snapshot.lock:
        snapshot.stations = info


def run_forever(conn: sqlite3.Connection, stop: threading.Event | None = None) -> None:
    """Poll station_status once per ttl and station_information once a day."""
    stop = stop or threading.Event()
    info_at = 0.0
    with httpx.Client(headers={"User-Agent": "docksense-student-project"}) as client:
        while not stop.is_set():
            try:
                if time.time() - info_at > 24 * 3600 or not SNAPSHOT.stations:
                    refresh_info(conn, client)
                    info_at = time.time()
                n = ingest_status(conn, fetch(client, config.STATION_STATUS_URL))
                log.info("gbfs: %d changed stations at %s", n, SNAPSHOT.last_updated)
            except Exception as e:  # keep collecting through network blips
                log.warning("gbfs fetch failed: %s", e)
            stop.wait(max(SNAPSHOT.ttl, 30))


def load_snapshot_from_db(conn: sqlite3.Connection, snapshot: Snapshot = SNAPSHOT) -> None:
    """Fill the snapshot from the database, for running the API without the live collector."""
    status = last_logged(conn)
    with snapshot.lock:
        snapshot.stations = load_info(conn)
        snapshot.status = {s: {k: v[k] for k in (*TRACKED, "last_reported")} for s, v in status.items()}
        snapshot.last_updated = max((v["ts"] for v in status.values()), default=0)
