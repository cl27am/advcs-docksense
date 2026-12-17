"""SQLite connection and schema. One file, WAL mode so the collector and API can share it."""
import sqlite3
from pathlib import Path

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS stations (
    station_id TEXT PRIMARY KEY,
    name TEXT, lat REAL, lon REAL, capacity INTEGER, region_id TEXT,
    updated_at INTEGER
);
CREATE TABLE IF NOT EXISTS status_log (
    station_id TEXT NOT NULL,
    ts INTEGER NOT NULL,              -- feed last_updated (unix seconds)
    bikes INTEGER, ebikes INTEGER, docks INTEGER,
    bikes_disabled INTEGER, docks_disabled INTEGER,
    is_renting INTEGER, is_returning INTEGER, last_reported INTEGER,
    PRIMARY KEY (station_id, ts)
);
CREATE TABLE IF NOT EXISTS weather_log (
    ts INTEGER PRIMARY KEY,
    temp_c REAL, precip_mm REAL, precip_next_hr_mm REAL, wind_kph REAL, snow_cm REAL
);
CREATE TABLE IF NOT EXISTS calendar (
    date TEXT PRIMARY KEY,            -- YYYY-MM-DD
    is_holiday INTEGER, is_school_day INTEGER, event_note TEXT
);
CREATE TABLE IF NOT EXISTS recommendations (
    recommendation_id TEXT PRIMARY KEY,
    device_id TEXT, ts INTEGER, path TEXT,
    from_lat REAL, from_lon REAL, to_lat REAL, to_lon REAL,
    model_version TEXT
);
CREATE TABLE IF NOT EXISTS predictions (
    prediction_id INTEGER PRIMARY KEY AUTOINCREMENT,
    recommendation_id TEXT,
    station_id TEXT, made_at INTEGER, target_ts INTEGER, horizon_min REAL,
    pred_bikes REAL, pred_docks REAL, p_bike REAL, p_dock REAL,
    model_version TEXT,
    actual_bikes INTEGER, actual_docks INTEGER   -- filled in by the nightly job
);
CREATE INDEX IF NOT EXISTS idx_pred_open ON predictions (target_ts) WHERE actual_bikes IS NULL;
CREATE TABLE IF NOT EXISTS events (
    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
    device_id TEXT, ts INTEGER, type TEXT, path TEXT, payload_json TEXT
);
CREATE INDEX IF NOT EXISTS idx_events_ts ON events (ts);
CREATE TABLE IF NOT EXISTS feedback (
    feedback_id INTEGER PRIMARY KEY AUTOINCREMENT,
    device_id TEXT, ts INTEGER, path TEXT, recommendation_id TEXT,
    station_id TEXT, outcome TEXT, detail TEXT, note TEXT
);
CREATE INDEX IF NOT EXISTS idx_feedback_station ON feedback (station_id, ts);
CREATE TABLE IF NOT EXISTS models (
    model_version TEXT PRIMARY KEY,
    trained_at INTEGER, train_until INTEGER,
    mae_by_horizon_json TEXT, within2_by_horizon_json TEXT,
    is_live INTEGER DEFAULT 0
);
"""


def connect(path: Path | str | None = None) -> sqlite3.Connection:
    path = Path(path or config.DB_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=False, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.executescript(SCHEMA)
    return conn
