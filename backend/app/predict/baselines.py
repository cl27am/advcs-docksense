"""The two baselines the model has to beat.

persistence:  bikes at arrival = bikes now (predicted change 0)
history:      bikes now + average change at this station, same weekday and time, over the last 4 weeks
"""
from __future__ import annotations

import math
import sqlite3

import numpy as np

from .. import config

WEEK = 7 * 86400


def persistence_change(n: int) -> np.ndarray:
    return np.zeros(n)


def history_change(hist: np.ndarray) -> np.ndarray:
    """Falls back to persistence (0) where no history exists yet."""
    return np.nan_to_num(np.asarray(hist, dtype=float), nan=0.0)


def bikes_at(conn: sqlite3.Connection, station_id: str, ts: int) -> int | None:
    row = conn.execute("SELECT bikes FROM status_log WHERE station_id=? AND ts<=? ORDER BY ts DESC LIMIT 1",
                       (station_id, ts)).fetchone()
    return None if row is None else row[0]


def history_profile(conn: sqlite3.Connection, station_id: str, now: int,
                    horizons=config.HORIZONS, weeks: int = 4) -> dict[int, float]:
    """Live version of the hist_d feature: average change over horizon h at this time of week,
    over the previous `weeks` weeks. NaN when there is no history yet."""
    out = {}
    for h in horizons:
        diffs = []
        for w in range(1, weeks + 1):
            t0 = now - w * WEEK
            a, b = bikes_at(conn, station_id, t0), bikes_at(conn, station_id, t0 + h * 60)
            if a is not None and b is not None:
                diffs.append(b - a)
        out[h] = float(np.mean(diffs)) if diffs else math.nan
    return out


def poisson_at_least_one(expected: float) -> float:
    """Chance of at least 1 when no classifier is trained yet. A placeholder until the model exists:
    treats the predicted count as the mean of a Poisson distribution."""
    return 1.0 - math.exp(-max(expected, 0.0))
