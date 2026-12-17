"""Live predictions for the API: features for the stations a rider is looking at, the live model
where it beat the baselines, and interpolation to the rider's arrival time."""
from __future__ import annotations

import math
import sqlite3
import threading
import time

import numpy as np
import pandas as pd

from .. import config
from ..collectors.gbfs import SNAPSHOT, Snapshot
from . import baselines, features, model as model_mod

HZ = (0, *config.HORIZONS)


class Predictor:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn
        self.bundle = model_mod.load_live(conn)
        self._lock = threading.Lock()
        self._nbrs: dict[str, list[str]] | None = None

    @property
    def version(self) -> str:
        return self.bundle.version if self.bundle else "baseline"

    def reload(self) -> None:
        self.bundle = model_mod.load_live(self.conn)

    def neighbours(self, stations: pd.DataFrame) -> dict[str, list[str]]:
        if self._nbrs is None or len(self._nbrs) != len(stations):
            self._nbrs = features.nearest_neighbours(stations)
        return self._nbrs

    def live_features(self, station_ids: list[str], now: int, snapshot: Snapshot) -> pd.DataFrame:
        stations = features.load_stations(self.conn)
        if stations.empty:
            stations = pd.DataFrame([{"station_id": s, **v} for s, v in snapshot.stations.items()])
        nb = self.neighbours(stations[["station_id", "lat", "lon"]].dropna())
        wanted = sorted({*station_ids, *(n for s in station_ids for n in nb.get(s, []))})
        start = now - 40 * 60
        status = features.load_status(self.conn, start, now, wanted)
        current = [{"station_id": s, "ts": now, **{k: snapshot.status[s][k] for k in features.COUNT_COLS}}
                   for s in wanted if s in snapshot.status]
        status = pd.concat([status, pd.DataFrame(current)], ignore_index=True)
        if status.empty:
            return pd.DataFrame()
        grid = features.to_grid(status, start, now)
        chosen, bad = features.load_user_signals(self.conn, start - 8 * 86400, now)
        df = features.build(grid, stations[stations["station_id"].isin(wanted)],
                            features.load_weather(self.conn, start, now), features.load_calendar(self.conn),
                            chosen, bad, with_targets=False)
        df = df[df["station_id"].isin(station_ids)].sort_values("ts").groupby("station_id").tail(1)
        for i, row in df.iterrows():
            for h, v in baselines.history_profile(self.conn, row["station_id"], now).items():
                df.at[i, f"hist_d{h}"] = v
        return df.set_index("station_id")

    def predict(self, station_ids: list[str], now: int | None = None,
                snapshot: Snapshot = SNAPSHOT) -> pd.DataFrame:
        """One row per station: bikes/docks now, predicted change and probabilities at each horizon."""
        now = now or int(time.time())
        with self._lock:
            df = self.live_features(station_ids, now, snapshot)
        if df.empty:
            return df
        model_preds = model_mod.predict(self.bundle, df.reset_index()).set_index(df.index) if self.bundle else None
        usable = df["bikes"] + df["docks"]
        for h in config.HORIZONS:
            use_model = model_preds is not None and self.bundle.use_model.get(h, False)
            if use_model:
                change = model_preds[f"pred_d{h}"]
            else:
                change = pd.Series(baselines.history_change(df[f"hist_d{h}"]), index=df.index)
            bikes = (df["bikes"] + change).clip(lower=0, upper=usable)
            df[f"bikes{h}"] = bikes
            df[f"docks{h}"] = usable - bikes
            if use_model:
                df[f"p_dock{h}"] = model_preds[f"p_dock{h}"]
                df[f"p_bike{h}"] = model_preds[f"p_bike{h}"]
            else:
                df[f"p_dock{h}"] = df[f"docks{h}"].map(baselines.poisson_at_least_one)
                df[f"p_bike{h}"] = df[f"bikes{h}"].map(baselines.poisson_at_least_one)
        df["bikes0"], df["docks0"] = df["bikes"], df["docks"]
        df["p_dock0"] = (df["docks"] >= 1).astype(float)
        df["p_bike0"] = (df["bikes"] >= 1).astype(float)
        return df


def at_minutes(row: pd.Series, minutes: float) -> dict:
    """Interpolate a station's predictions to `minutes` from now (capped at the last horizon)."""
    m = min(max(minutes, 0), HZ[-1])
    out = {}
    for key in ("bikes", "docks", "p_dock", "p_bike"):
        out[key] = float(np.interp(m, HZ, [row[f"{key}{h}"] for h in HZ]))
    out["minutes"] = m
    out["beyond_horizon"] = minutes > HZ[-1]
    return out
