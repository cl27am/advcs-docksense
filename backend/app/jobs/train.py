"""Weekly retrain: `python -m app.jobs.train` from backend/.

1. Build features over all history.
2. Hold out the most recent week. Train a candidate on everything before it.
3. Score candidate, live model and both baselines on that week.
4. Per horizon, the candidate is used only where it beats both baselines. It goes live only if it
   also beats the live model (or there is none yet).
5. The promoted model is refit on all data, including the held-out week."""
from __future__ import annotations

import argparse
import json
import logging
import time

from .. import config, db
from ..predict import evaluate, features, model as model_mod

log = logging.getLogger(__name__)
WEEK = 7 * 86400
MIN_DAYS = 8


def run(conn, now: int | None = None, min_days: int = MIN_DAYS) -> dict:
    now = now or int(time.time())
    first = conn.execute("SELECT MIN(ts) FROM status_log").fetchone()[0]
    if first is None or now - first < min_days * 86400:
        days = 0 if first is None else (now - first) / 86400
        return {"status": "not_enough_data", "days_of_history": round(days, 1), "needed": min_days}

    stations = features.load_stations(conn)
    codes = model_mod.station_codes(stations["station_id"].tolist())
    frame = features.build_from_db(conn, first, now, codes)
    split = int(frame["ts"].max()) - WEEK
    train = frame[frame["ts"] < split - max(config.HORIZONS) * 60]
    test = frame[frame["ts"] >= split]

    candidate = model_mod.train(train, codes)
    cand_scores = evaluate.score_all(test, candidate)
    live = model_mod.load_live(conn)
    live_scores = evaluate.score_all(test, live)["model"] if live else {}

    for h in config.HORIZONS:
        m = cand_scores["model"][h]["mae"]
        candidate.use_model[h] = m < cand_scores["persistence"][h]["mae"] and m < cand_scores["history"][h]["mae"]
    beats_live = (not live_scores) or (
        sum(cand_scores["model"][h]["mae"] for h in config.HORIZONS)
        < sum(live_scores[h]["mae"] for h in config.HORIZONS))

    report = {"status": "trained", "test_week_start": split, "scores": cand_scores,
              "live_model_scores": live_scores, "promoted": bool(beats_live)}
    if beats_live:
        final = model_mod.train(frame, codes, version=candidate.version)
        final.use_model, final.metrics = candidate.use_model, cand_scores
        model_mod.save(final, conn, live=True)
        report["version"] = final.version
        report["use_model"] = final.use_model
    return report


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-days", type=int, default=MIN_DAYS)
    args = ap.parse_args()
    rep = run(db.connect(), min_days=args.min_days)
    if rep["status"] == "trained":
        evaluate.print_report(rep["scores"])
        print("promoted:", rep["promoted"], "| model used at horizons:",
              [h for h, u in rep.get("use_model", {}).items() if u])
    else:
        print(json.dumps(rep, indent=2))
