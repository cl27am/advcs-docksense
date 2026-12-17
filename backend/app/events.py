"""Anonymous usage events and feedback. No accounts: each browser has a random device_id.
Any lat/lon in a payload is rounded to ~100 m before it is stored."""
from __future__ import annotations

import json
import sqlite3
import time

from . import geo

EVENT_TYPES = {"search", "recommendation_shown", "station_chosen", "arrival", "feedback", "consent"}
PATHS = {"bike", "dock", "plan"}
OUTCOMES = {"yes", "no", "skipped"}


def _round_payload(obj):
    if isinstance(obj, dict):
        return {k: (geo.round_location(v) if k in ("lat", "lon", "from_lat", "from_lon", "to_lat", "to_lon")
                    and isinstance(v, (int, float)) else _round_payload(v)) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_round_payload(v) for v in obj]
    return obj


def log_event(conn: sqlite3.Connection, device_id: str, type_: str, path: str | None, payload: dict) -> int:
    if type_ not in EVENT_TYPES:
        raise ValueError(f"unknown event type {type_!r}")
    if path is not None and path not in PATHS:
        raise ValueError(f"unknown path {path!r}")
    cur = conn.execute("INSERT INTO events (device_id, ts, type, path, payload_json) VALUES (?,?,?,?,?)",
                       (device_id, int(time.time()), type_, path, json.dumps(_round_payload(payload))))
    conn.commit()
    return cur.lastrowid


def log_feedback(conn: sqlite3.Connection, device_id: str, path: str, recommendation_id: str | None,
                 station_id: str | None, outcome: str, detail: str | None = None, note: str | None = None) -> int:
    if path not in PATHS:
        raise ValueError(f"unknown path {path!r}")
    if outcome not in OUTCOMES:
        raise ValueError(f"outcome must be one of {sorted(OUTCOMES)}")
    cur = conn.execute(
        "INSERT INTO feedback (device_id, ts, path, recommendation_id, station_id, outcome, detail, note) "
        "VALUES (?,?,?,?,?,?,?,?)",
        (device_id, int(time.time()), path, recommendation_id, station_id, outcome, detail, (note or "")[:500]))
    conn.commit()
    return cur.lastrowid
