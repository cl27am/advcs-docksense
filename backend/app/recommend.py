"""Pick 3 to 5 stations for each app path, ranked by the chance of a bike or open dock at
arrival, distance, and how often riders have reported problems there."""
from __future__ import annotations

import json
import sqlite3
import time
import uuid

import numpy as np
import pandas as pd

from . import geo
from .collectors.gbfs import SNAPSHOT, Snapshot
from .predict.service import Predictor, at_minutes

SEARCH_RADII_M = (500, 800, 1200, 2000)
WALK_PENALTY_PER_MIN = 0.02   # a 5-minute walk costs as much as 10 points of probability


def nearby(lat: float, lon: float, snapshot: Snapshot, min_count: int = 5) -> list[tuple[str, float]]:
    """Stations within the smallest radius holding at least `min_count`, nearest first."""
    if not snapshot.stations:
        return []
    ids = list(snapshot.stations)
    d = np.array([geo.haversine_km(lat, lon, snapshot.stations[s]["lat"], snapshot.stations[s]["lon"]) * 1000
                  for s in ids])
    order = np.argsort(d)
    for r in SEARCH_RADII_M:
        hits = [(ids[i], float(d[i])) for i in order if d[i] <= r]
        if len(hits) >= min_count or r == SEARCH_RADII_M[-1]:
            live = [(s, m) for s, m in hits if s in snapshot.status
                    and (snapshot.status[s]["is_renting"] or snapshot.status[s]["is_returning"])]
            return live[:15]
    return []


def reliability(conn: sqlite3.Connection, station_ids: list[str], days: int = 30) -> dict[str, float]:
    """Share of good outcomes in recent feedback, with a prior of 1 good and 1 bad (so 0.5 to 1 early on
    reads as neutral). Used to push down stations riders keep reporting as full or broken."""
    since = int(time.time()) - days * 86400
    q = (f"SELECT station_id, SUM(outcome='yes') good, SUM(outcome='no') bad FROM feedback "
         f"WHERE ts>=? AND station_id IN ({','.join('?' * len(station_ids))}) GROUP BY station_id")
    rows = {r["station_id"]: r for r in conn.execute(q, [since, *station_ids])}
    out = {}
    for s in station_ids:
        good, bad = (rows[s]["good"], rows[s]["bad"]) if s in rows else (0, 0)
        out[s] = (good + 3) / (good + bad + 3)   # 1.0 with no reports, drops as bad reports pile up
    return out


def _rank(conn, predictor: Predictor, candidates: list[tuple[str, float]], minutes_fn, prob_key: str,
          walk_fn, snapshot: Snapshot, now: int, k: int = 5) -> list[dict]:
    ids = [s for s, _ in candidates]
    preds = predictor.predict(ids, now, snapshot)
    rel = reliability(conn, ids)
    out = []
    for sid, dist_m in candidates:
        if sid not in preds.index:
            continue
        info = snapshot.stations[sid]
        arrive = minutes_fn(info)
        p = at_minutes(preds.loc[sid], arrive)
        walk = walk_fn(info)
        score = p[prob_key] * rel[sid] - WALK_PENALTY_PER_MIN * walk
        out.append({
            "station_id": sid, "name": info.get("name"), "lat": info["lat"], "lon": info["lon"],
            "distance_m": round(dist_m), "walk_min": round(walk, 1), "arrival_min": round(arrive, 1),
            "now": {"bikes": int(preds.loc[sid, "bikes"]), "docks": int(preds.loc[sid, "docks"]),
                    "ebikes": int(preds.loc[sid, "ebikes"])},
            "at_arrival": {"bikes": round(p["bikes"], 1), "docks": round(p["docks"], 1),
                           "p_bike": round(p["p_bike"], 2), "p_dock": round(p["p_dock"], 2),
                           "beyond_horizon": p["beyond_horizon"]},
            "reliability": round(rel[sid], 2), "score": score,
        })
    out.sort(key=lambda r: r["score"], reverse=True)
    return out[:k]


def _log(conn, rec_id: str, device_id: str | None, path: str, now: int, rows: list[dict], version: str,
         from_ll, to_ll) -> None:
    conn.execute("INSERT INTO recommendations VALUES (?,?,?,?,?,?,?,?,?)",
                 (rec_id, device_id, now, path, geo.round_location(from_ll[0]), geo.round_location(from_ll[1]),
                  geo.round_location(to_ll[0]), geo.round_location(to_ll[1]), version))
    for r in rows:
        cur = conn.execute(
            "INSERT INTO predictions (recommendation_id, station_id, made_at, target_ts, horizon_min, pred_bikes, "
            "pred_docks, p_bike, p_dock, model_version) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (rec_id, r["station_id"], now, now + int(r["arrival_min"] * 60), r["arrival_min"],
             r["at_arrival"]["bikes"], r["at_arrival"]["docks"], r["at_arrival"]["p_bike"],
             r["at_arrival"]["p_dock"], version))
        r["prediction_id"] = cur.lastrowid
        r.pop("score", None)
    if device_id:
        conn.execute("INSERT INTO events (device_id, ts, type, path, payload_json) VALUES (?,?,?,?,?)",
                     (device_id, now, "recommendation_shown", path, json.dumps(
                         {"recommendation_id": rec_id, "stations": [r["station_id"] for r in rows]})))
    conn.commit()


def recommend(conn: sqlite3.Connection, predictor: Predictor, path: str, from_lat: float, from_lon: float,
              to_lat: float | None = None, to_lon: float | None = None, device_id: str | None = None,
              snapshot: Snapshot = SNAPSHOT, now: int | None = None) -> dict:
    now = now or int(time.time())
    rec_id = uuid.uuid4().hex
    result: dict = {"recommendation_id": rec_id, "path": path, "model_version": predictor.version,
                    "data_updated_at": snapshot.last_updated}

    pickup: list[dict] = []
    if path in ("bike", "plan"):
        cands = nearby(from_lat, from_lon, snapshot)
        walk = lambda i: geo.walk_minutes(from_lat, from_lon, i["lat"], i["lon"])
        pickup = _rank(conn, predictor, cands, walk, "p_bike", walk, snapshot, now)
        result["pickup"] = pickup

    if path in ("dock", "plan"):
        if to_lat is None or to_lon is None:
            raise ValueError("dock and plan paths need a destination")
        # in the plan path the ride starts at the best pickup station, after the walk there
        start = pickup[0] if pickup else {"lat": from_lat, "lon": from_lon, "walk_min": 0}
        cands = nearby(to_lat, to_lon, snapshot)
        arrive = lambda i: start["walk_min"] + geo.ride_minutes(start["lat"], start["lon"], i["lat"], i["lon"])
        walk = lambda i: geo.walk_minutes(i["lat"], i["lon"], to_lat, to_lon)
        result["dropoff"] = _rank(conn, predictor, cands, arrive, "p_dock", walk, snapshot, now)

    shown = result.get("pickup", []) + result.get("dropoff", [])
    _log(conn, rec_id, device_id, path, now, shown, predictor.version, (from_lat, from_lon), (to_lat, to_lon))
    return result
