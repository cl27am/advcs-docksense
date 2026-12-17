"""Nightly: fill in what really happened for every prediction the app served, and drop old
raw events. Run with `python -m app.jobs.nightly` from backend/ (cron, or Task Scheduler)."""
import logging
import time

from .. import config, db
from ..predict.baselines import bikes_at

log = logging.getLogger(__name__)


def join_outcomes(conn, now: int | None = None) -> int:
    now = now or int(time.time())
    rows = conn.execute("SELECT prediction_id, station_id, target_ts FROM predictions "
                        "WHERE actual_bikes IS NULL AND target_ts <= ?", (now - 120,)).fetchall()
    n = 0
    for r in rows:
        got = conn.execute("SELECT bikes, docks FROM status_log WHERE station_id=? AND ts<=? ORDER BY ts DESC LIMIT 1",
                           (r["station_id"], r["target_ts"])).fetchone()
        if got:
            conn.execute("UPDATE predictions SET actual_bikes=?, actual_docks=? WHERE prediction_id=?",
                         (got["bikes"], got["docks"], r["prediction_id"]))
            n += 1
    conn.commit()
    return n


def purge_old(conn, now: int | None = None) -> None:
    cutoff = (now or int(time.time())) - config.EVENT_RETENTION_DAYS * 86400
    conn.execute("DELETE FROM events WHERE ts < ?", (cutoff,))
    conn.execute("DELETE FROM feedback WHERE ts < ?", (cutoff,))
    conn.commit()


def served_accuracy(conn, days: int = 7) -> dict:
    """How the predictions riders actually saw did, by rounded horizon."""
    since = int(time.time()) - days * 86400
    rows = conn.execute(
        "SELECT CAST(ROUND(horizon_min / 15.0) * 15 AS INT) h, COUNT(*) n, "
        "AVG(ABS(pred_bikes - actual_bikes)) mae, AVG(ABS(pred_bikes - actual_bikes) <= 2) within2 "
        "FROM predictions WHERE actual_bikes IS NOT NULL AND made_at >= ? GROUP BY h", (since,)).fetchall()
    return {r["h"]: dict(r) for r in rows}


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    conn = db.connect()
    print("outcomes joined:", join_outcomes(conn))
    purge_old(conn)
    print("served accuracy, last 7 days:", served_accuracy(conn))
