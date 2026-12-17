import copy
import datetime as dt
import json
from pathlib import Path

from app.collectors import calendar, gbfs, weather

FIX = json.loads((Path(__file__).parent / "fixtures" / "station_status.json").read_text())


def test_status_logs_only_changes(conn):
    snap = gbfs.Snapshot()
    assert gbfs.ingest_status(conn, FIX, snap) == 3
    # same feed timestamp again: nothing written
    assert gbfs.ingest_status(conn, FIX, snap) == 0
    nxt = copy.deepcopy(FIX)
    nxt["last_updated"] += 60
    nxt["data"]["stations"][0]["num_bikes_available"] = 4
    nxt["data"]["stations"][0]["num_docks_available"] = 11
    assert gbfs.ingest_status(conn, nxt, snap) == 1
    assert conn.execute("SELECT COUNT(*) FROM status_log").fetchone()[0] == 4
    assert snap.status["a"]["bikes"] == 4


def test_restart_does_not_relog_unchanged(conn):
    gbfs.ingest_status(conn, FIX, gbfs.Snapshot())
    nxt = copy.deepcopy(FIX)
    nxt["last_updated"] += 60
    assert gbfs.ingest_status(conn, nxt, gbfs.Snapshot()) == 0   # fresh snapshot, reads last rows from db


def test_etag_changes_with_feed():
    s = gbfs.Snapshot(last_updated=1)
    e1 = s.etag
    s.last_updated = 2
    assert s.etag != e1


def test_weather_parse():
    row = weather.parse({"current": {"temperature_2m": 3.5, "precipitation": 0.2, "wind_speed_10m": 14,
                                     "snow_depth": 0}, "hourly": {"precipitation": [0.2, 1.1]}}, 100)
    assert row == (100, 3.5, 0.2, 1.1, 14, 0)


def test_holidays():
    h = calendar.federal_holidays(2026)
    assert dt.date(2026, 11, 26) in h      # Thanksgiving, 4th Thursday
    assert dt.date(2026, 9, 7) in h        # Labor Day, 1st Monday
    assert dt.date(2026, 5, 25) in h       # Memorial Day, last Monday
    assert dt.date(2027, 1, 18) in calendar.federal_holidays(2027)  # MLK Day


def test_school_day_override():
    d = dt.date(2026, 12, 28)              # a Monday in winter break
    assert calendar.day_info(d)["is_school_day"] == 1
    assert calendar.day_info(d, {"2026-12-28": {"is_school_day": "0", "event_note": "winter recess"}})["is_school_day"] == 0
