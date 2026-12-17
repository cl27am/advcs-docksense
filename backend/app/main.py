"""DockSense API. Run from backend/: `uvicorn app.main:app --reload`."""
from __future__ import annotations

import logging
import threading
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field

from . import config, db, events, geo, recommend
from .collectors import gbfs
from .jobs import nightly
from .predict.service import Predictor

log = logging.getLogger("docksense")


class State:
    conn = None
    predictor: Predictor | None = None
    stop = threading.Event()


@asynccontextmanager
async def lifespan(app: FastAPI):
    State.conn = db.connect()
    State.predictor = Predictor(State.conn)
    if config.COLLECT_IN_API:
        from .collect import start_threads
        start_threads(State.stop)
    else:
        gbfs.load_snapshot_from_db(State.conn)
    yield
    State.stop.set()


app = FastAPI(title="DockSense", lifespan=lifespan)


@app.get("/api/health")
def health():
    snap = gbfs.SNAPSHOT
    return {"ok": True, "stations": len(snap.stations), "data_updated_at": snap.last_updated,
            "model_version": State.predictor.version if State.predictor else None}


@app.get("/api/stations")
def stations(request: Request, response: Response, lat: float, lon: float, radius_m: int = Query(800, ge=50, le=3000)):
    """Current counts for stations near a point. Answers 304 with no body when nothing changed since
    the client's last copy, so a phone polling this costs almost nothing between feed updates."""
    snap = gbfs.SNAPSHOT
    etag = f'"{snap.etag}-{geo.round_location(lat)}-{geo.round_location(lon)}-{radius_m}"'
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers={"ETag": etag})
    response.headers["ETag"] = etag
    response.headers["Cache-Control"] = "no-cache"
    out = []
    for sid, info in snap.stations.items():
        d = geo.haversine_km(lat, lon, info["lat"], info["lon"]) * 1000
        if d <= radius_m and sid in snap.status:
            s = snap.status[sid]
            out.append({"station_id": sid, "name": info["name"], "lat": info["lat"], "lon": info["lon"],
                        "capacity": info["capacity"], "distance_m": round(d), "bikes": s["bikes"],
                        "ebikes": s["ebikes"], "docks": s["docks"], "is_renting": s["is_renting"],
                        "is_returning": s["is_returning"]})
    out.sort(key=lambda r: r["distance_m"])
    return {"data_updated_at": snap.last_updated, "ttl": snap.ttl, "stations": out[:40]}


@app.get("/api/recommend")
def get_recommendation(path: Literal["bike", "dock", "plan"], from_lat: float, from_lon: float,
                       to_lat: float | None = None, to_lon: float | None = None, device_id: str | None = None):
    try:
        return recommend.recommend(State.conn, State.predictor, path, from_lat, from_lon, to_lat, to_lon, device_id)
    except ValueError as e:
        raise HTTPException(400, str(e))


class EventIn(BaseModel):
    device_id: str = Field(min_length=8, max_length=64)
    type: str
    path: Literal["bike", "dock", "plan"] | None = None
    payload: dict = {}


@app.post("/api/events", status_code=201)
def post_event(e: EventIn):
    try:
        return {"event_id": events.log_event(State.conn, e.device_id, e.type, e.path, e.payload)}
    except ValueError as err:
        raise HTTPException(400, str(err))


class FeedbackIn(BaseModel):
    device_id: str = Field(min_length=8, max_length=64)
    path: Literal["bike", "dock", "plan"]
    recommendation_id: str | None = None
    station_id: str | None = None
    outcome: Literal["yes", "no", "skipped"]
    detail: str | None = Field(None, max_length=40)
    note: str | None = Field(None, max_length=500)


@app.post("/api/feedback", status_code=201)
def post_feedback(f: FeedbackIn):
    return {"feedback_id": events.log_feedback(State.conn, f.device_id, f.path, f.recommendation_id,
                                               f.station_id, f.outcome, f.detail, f.note)}


@app.get("/api/model")
def model_info():
    rows = State.conn.execute("SELECT * FROM models ORDER BY trained_at DESC LIMIT 5").fetchall()
    return {"live": State.predictor.version, "recent": [dict(r) for r in rows],
            "served_accuracy_7d": nightly.served_accuracy(State.conn)}
