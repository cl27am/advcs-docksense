"""Feature building, shared by training and live prediction so both see identical inputs.

Input is status_log (one row per station whenever its counts change). It is laid on a
regular grid (5 min by default) per station, then each grid row gets the features in the
design doc's "Features tracked" table plus, for training, the targets at each horizon.
"""
from __future__ import annotations

import json
import sqlite3

import numpy as np
import pandas as pd

from .. import config

TZ = "America/New_York"
COUNT_COLS = ["bikes", "ebikes", "docks", "bikes_disabled", "docks_disabled",
              "is_renting", "is_returning", "last_reported"]

FEATURES = [
    # current state
    "bikes", "ebikes", "docks", "bikes_disabled", "docks_disabled", "capacity", "fill",
    "ebike_share", "is_renting", "is_returning", "stale_min",
    # recent trend
    "d_bikes_5", "d_bikes_15", "d_bikes_30",
    # neighbours
    "nbr_fill", "nbr_d_fill_15",
    # history (one column per horizon)
    *[f"hist_d{h}" for h in config.HORIZONS],
    # time and calendar
    "minute_of_day", "weekday", "is_weekend", "month", "is_holiday", "is_school_day", "is_daylight",
    # weather
    "temp_c", "precip_mm", "precip_next_hr_mm", "wind_kph", "snow_cm",
    # users (zero until the app has users)
    "users_heading_30m", "bad_reports_7d",
    # which station, as a category
    "station_code",
]


# ---------- loading ----------

def load_stations(conn: sqlite3.Connection) -> pd.DataFrame:
    return pd.read_sql_query("SELECT station_id, name, lat, lon, capacity FROM stations", conn)


def load_status(conn: sqlite3.Connection, start: int, end: int, station_ids=None) -> pd.DataFrame:
    """Rows in [start, end] plus the last row before start for each station (so the grid starts filled)."""
    where, args = "", []
    if station_ids is not None:
        where = f" AND station_id IN ({','.join('?' * len(station_ids))})"
        args = list(station_ids)
    q = (f"SELECT * FROM status_log WHERE ts BETWEEN ? AND ?{where} "
         f"UNION ALL SELECT s.* FROM status_log s JOIN (SELECT station_id, MAX(ts) ts FROM status_log "
         f"WHERE ts < ?{where} GROUP BY station_id) m USING (station_id, ts)")
    return pd.read_sql_query(q, conn, params=[start, end, *args, start, *args])


def load_weather(conn, start, end) -> pd.DataFrame:
    return pd.read_sql_query("SELECT * FROM weather_log WHERE ts BETWEEN ? AND ? ORDER BY ts",
                             conn, params=[start - 6 * 3600, end])


def load_calendar(conn) -> pd.DataFrame:
    return pd.read_sql_query("SELECT date, is_holiday, is_school_day FROM calendar", conn)


def load_user_signals(conn, start, end) -> tuple[pd.DataFrame, pd.DataFrame]:
    ev = pd.read_sql_query("SELECT ts, payload_json FROM events WHERE type='station_chosen' AND ts BETWEEN ? AND ?",
                           conn, params=[start - 3600, end])
    ev["station_id"] = [json.loads(p or "{}").get("station_id") for p in ev["payload_json"]]
    fb = pd.read_sql_query("SELECT ts, station_id FROM feedback WHERE outcome='no' AND ts BETWEEN ? AND ?",
                           conn, params=[start - 8 * 86400, end])
    return ev[["station_id", "ts"]].dropna(), fb.dropna()


# ---------- helpers ----------

def to_grid(status: pd.DataFrame, start: int, end: int, step_min: int = config.GRID_MIN) -> pd.DataFrame:
    """Last known counts for every station at every grid time in [start, end]."""
    step = step_min * 60
    times = np.arange(start - start % step, end + 1, step, dtype="int64")
    stations = status["station_id"].unique()
    left = pd.DataFrame({"ts": np.repeat(times, len(stations)),
                         "station_id": np.tile(stations, len(times))})
    right = status.sort_values("ts")[["station_id", "ts", *COUNT_COLS]].copy()
    right["ts"] = right["ts"].astype("int64")
    grid = pd.merge_asof(left.sort_values("ts"), right, on="ts", by="station_id", direction="backward")
    return grid.dropna(subset=["bikes"]).sort_values(["station_id", "ts"]).reset_index(drop=True)


def nearest_neighbours(stations: pd.DataFrame, k: int = 5) -> dict[str, list[str]]:
    lat = np.radians(stations["lat"].to_numpy())
    lon = np.radians(stations["lon"].to_numpy())
    # equirectangular distance is plenty accurate inside one city
    x = lon[:, None] - lon[None, :]
    x = x * np.cos((lat[:, None] + lat[None, :]) / 2)
    d = np.hypot(x, lat[:, None] - lat[None, :])
    np.fill_diagonal(d, np.inf)
    idx = np.argsort(d, axis=1)[:, :k]
    ids = stations["station_id"].to_numpy()
    return {ids[i]: list(ids[idx[i]]) for i in range(len(ids))}


def solar_daylight(ts: np.ndarray, lat: float = config.WEATHER_LAT, lon: float = config.WEATHER_LON) -> np.ndarray:
    """1 when the sun is above the horizon (NOAA approximation, good to a few minutes)."""
    t = pd.to_datetime(ts, unit="s", utc=True)
    doy = t.day_of_year.to_numpy()
    hour = (t.hour + t.minute / 60).to_numpy()
    g = 2 * np.pi / 365 * (doy - 1 + (hour - 12) / 24)
    decl = (0.006918 - 0.399912 * np.cos(g) + 0.070257 * np.sin(g) - 0.006758 * np.cos(2 * g)
            + 0.000907 * np.sin(2 * g) - 0.002697 * np.cos(3 * g) + 0.00148 * np.sin(3 * g))
    eqtime = 229.18 * (0.000075 + 0.001868 * np.cos(g) - 0.032077 * np.sin(g)
                       - 0.014615 * np.cos(2 * g) - 0.040849 * np.sin(2 * g))
    solar_min = hour * 60 + eqtime + 4 * lon
    ha = np.radians(solar_min / 4 - 180)
    la = np.radians(lat)
    elev = np.degrees(np.arcsin(np.sin(la) * np.sin(decl) + np.cos(la) * np.cos(decl) * np.cos(ha)))
    return (elev > -0.833).astype(int)


def rolling_counts(grid: pd.DataFrame, events: pd.DataFrame, window_s: int) -> np.ndarray:
    """Per grid row: number of events at that station in (ts - window, ts]."""
    out = np.zeros(len(grid), dtype=int)
    if events.empty:
        return out
    by_station = {s: np.sort(g["ts"].to_numpy()) for s, g in events.groupby("station_id")}
    for s, idx in grid.groupby("station_id").indices.items():
        arr = by_station.get(s)
        if arr is None:
            continue
        t = grid["ts"].to_numpy()[idx]
        out[idx] = np.searchsorted(arr, t, "right") - np.searchsorted(arr, t - window_s, "right")
    return out


# ---------- main builder ----------

def build(grid: pd.DataFrame, stations: pd.DataFrame, weather: pd.DataFrame, calendar: pd.DataFrame,
          chosen: pd.DataFrame | None = None, bad_reports: pd.DataFrame | None = None,
          station_codes: dict[str, int] | None = None, with_targets: bool = True,
          step_min: int = config.GRID_MIN) -> pd.DataFrame:
    df = grid.merge(stations[["station_id", "lat", "lon", "capacity"]], on="station_id", how="left")
    df = df.sort_values(["station_id", "ts"]).reset_index(drop=True)
    usable = df["bikes"] + df["docks"] + df["bikes_disabled"] + df["docks_disabled"]
    df["capacity"] = df["capacity"].where(df["capacity"] > 0, usable)
    df["fill"] = df["bikes"] / df["capacity"].clip(lower=1)
    df["ebike_share"] = df["ebikes"] / df["bikes"].clip(lower=1)
    df["stale_min"] = ((df["ts"] - df["last_reported"]) / 60).clip(0, 1440)

    g = df.groupby("station_id", sort=False)
    for m in (5, 15, 30):
        k = max(1, m // step_min)
        df[f"d_bikes_{m}"] = df["bikes"] - g["bikes"].shift(k)

    # neighbours: mean fill of the 5 nearest stations at the same time
    nbrs = nearest_neighbours(stations.dropna(subset=["lat", "lon"]))
    fill_wide = df.pivot_table(index="ts", columns="station_id", values="fill")
    nbr_fill = pd.DataFrame(index=fill_wide.index)
    for s in fill_wide.columns:
        cols = [c for c in nbrs.get(s, []) if c in fill_wide.columns]
        nbr_fill[s] = fill_wide[cols].mean(axis=1) if cols else np.nan
    k15 = max(1, 15 // step_min)
    nbr_d = nbr_fill - nbr_fill.shift(k15)
    long_f = nbr_fill.stack(future_stack=True).rename("nbr_fill")
    long_d = nbr_d.stack(future_stack=True).rename("nbr_d_fill_15")
    df = df.join(long_f, on=["ts", "station_id"]).join(long_d, on=["ts", "station_id"])

    # time, calendar, daylight
    local = pd.to_datetime(df["ts"], unit="s", utc=True).dt.tz_convert(TZ)
    df["minute_of_day"] = local.dt.hour * 60 + local.dt.minute
    df["weekday"] = local.dt.day_of_week
    df["is_weekend"] = (df["weekday"] >= 5).astype(int)
    df["month"] = local.dt.month
    df["date"] = local.dt.strftime("%Y-%m-%d")
    df = df.merge(calendar, on="date", how="left")
    df["is_holiday"] = df["is_holiday"].fillna(0)
    df["is_school_day"] = df["is_school_day"].fillna(((df["weekday"] < 5) & (df["is_holiday"] == 0)).astype(int))
    df["is_daylight"] = solar_daylight(df["ts"].to_numpy())

    # weather: latest reading at or before each row, if under 2 h old
    wcols = ["temp_c", "precip_mm", "precip_next_hr_mm", "wind_kph", "snow_cm"]
    if weather.empty:
        for c in wcols:
            df[c] = np.nan
    else:
        w = weather.sort_values("ts")[["ts", *wcols]].astype({"ts": "int64"})
        df = pd.merge_asof(df.sort_values("ts"), w, on="ts", direction="backward", tolerance=7200)

    # users
    df = df.sort_values(["station_id", "ts"]).reset_index(drop=True)
    df["users_heading_30m"] = rolling_counts(df, chosen if chosen is not None else pd.DataFrame(), 1800)
    df["bad_reports_7d"] = rolling_counts(df, bad_reports if bad_reports is not None else pd.DataFrame(), 7 * 86400)

    codes = station_codes or {}
    df["station_code"] = df["station_id"].map(codes).fillna(-1).astype(int)

    # targets, and the history feature built only from past weeks' targets
    g = df.groupby("station_id", sort=False)
    step = step_min * 60
    full_index = np.arange(df["ts"].min(), df["ts"].max() + 1, step, dtype="int64")
    week_rows = 7 * 86400 // step
    for h in config.HORIZONS:
        k = h // step_min
        fut_bikes = g["bikes"].shift(-k)
        df[f"target_d{h}"] = fut_bikes - df["bikes"]
        df[f"future_bikes{h}"] = fut_bikes
        df[f"future_docks{h}"] = g["docks"].shift(-k)
        # mean change at this station, same weekday and time, over the previous 4 weeks
        wide = df.pivot_table(index="ts", columns="station_id", values=f"target_d{h}", dropna=False)
        wide = wide.reindex(full_index)
        total = np.zeros(wide.shape, dtype=np.float32)
        count = np.zeros(wide.shape, dtype=np.float32)
        for w in range(1, 5):
            past = wide.shift(w * week_rows).to_numpy(dtype=np.float32)
            seen = ~np.isnan(past)
            total += np.where(seen, past, 0)
            count += seen
        with np.errstate(invalid="ignore", divide="ignore"):
            hist = pd.DataFrame(np.where(count > 0, total / count, np.nan), index=wide.index, columns=wide.columns)
        df = df.join(hist.stack(future_stack=True).rename(f"hist_d{h}"), on=["ts", "station_id"])
    if not with_targets:
        df = df.drop(columns=[c for c in df.columns if c.startswith(("target_d", "future_"))])
    return df


def build_from_db(conn: sqlite3.Connection, start: int, end: int, station_codes=None) -> pd.DataFrame:
    status = load_status(conn, start, end)
    if status.empty:
        return pd.DataFrame()
    stations = load_stations(conn)
    chosen, bad = load_user_signals(conn, start, end)
    grid = to_grid(status, start, end)
    return build(grid, stations, load_weather(conn, start, end), load_calendar(conn), chosen, bad, station_codes)
