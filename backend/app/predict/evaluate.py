"""Time-split backtest: train on everything before a week, score on that week, roll forward.

Reports per horizon, for the model and both baselines: mean absolute error in bikes, share of
predictions within +/-2 bikes and within +/-2 docks, and the same at the busiest 20% of stations."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .. import config
from . import baselines, model as model_mod

WEEK = 7 * 86400


def _score(pred_change: np.ndarray, d: pd.DataFrame, h: int) -> dict:
    actual_bikes = d[f"future_bikes{h}"].to_numpy()
    pred_bikes = np.clip(d["bikes"].to_numpy() + pred_change, 0, d["capacity"].to_numpy())
    usable = (d["bikes"] + d["docks"]).to_numpy()
    pred_docks = np.clip(usable - pred_bikes, 0, None)
    err_b = np.abs(pred_bikes - actual_bikes)
    err_d = np.abs(pred_docks - d[f"future_docks{h}"].to_numpy())
    return {"mae": float(err_b.mean()), "within2": float((err_b <= 2).mean()),
            "within2_docks": float((err_d <= 2).mean()), "n": int(len(d))}


def score_all(frame: pd.DataFrame, bundle: model_mod.Bundle | None) -> dict:
    """Scores on `frame` (a held-out period). Keys: method -> horizon -> metrics."""
    res = {"persistence": {}, "history": {}, "model": {}, "busy_model": {}, "busy_persistence": {}}
    busy_cut = frame.groupby("station_id")["d_bikes_15"].apply(lambda s: s.abs().mean()).quantile(0.8)
    busy_ids = set(frame.groupby("station_id")["d_bikes_15"].apply(lambda s: s.abs().mean())
                   .loc[lambda s: s >= busy_cut].index)
    preds = model_mod.predict(bundle, frame) if bundle else None
    for h in config.HORIZONS:
        mask = frame[f"future_bikes{h}"].notna().to_numpy()
        d = frame[mask]
        res["persistence"][h] = _score(baselines.persistence_change(len(d)), d, h)
        res["history"][h] = _score(baselines.history_change(d[f"hist_d{h}"]), d, h)
        busy = d["station_id"].isin(busy_ids).to_numpy()
        res["busy_persistence"][h] = _score(baselines.persistence_change(busy.sum()), d[busy], h)
        if preds is not None:
            p = preds[f"pred_d{h}"].to_numpy()[mask]
            res["model"][h] = _score(p, d, h)
            res["busy_model"][h] = _score(p[busy], d[busy], h)
    return res


def backtest(frame: pd.DataFrame, codes: dict[str, int], test_weeks: int = 1) -> list[dict]:
    """Rolling backtest over the last `test_weeks` full weeks of `frame`."""
    end = int(frame["ts"].max())
    out = []
    for i in range(test_weeks, 0, -1):
        start = end - i * WEEK
        train, test = frame[frame["ts"] < start], frame[(frame["ts"] >= start) & (frame["ts"] < start + WEEK)]
        # drop training rows whose targets reach into the test week
        train = train[train["ts"] < start - max(config.HORIZONS) * 60]
        if train.empty or test.empty:
            continue
        b = model_mod.train(train, codes, version="backtest")
        out.append({"test_start": start, "scores": score_all(test, b)})
    return out


def print_report(scores: dict) -> None:
    print(f"{'horizon':>8} {'method':>12} {'MAE bikes':>10} {'within 2 bikes':>15} {'within 2 docks':>15}")
    for h in config.HORIZONS:
        for m in ("persistence", "history", "model", "busy_persistence", "busy_model"):
            if h in scores.get(m, {}):
                s = scores[m][h]
                print(f"{h:>6}min {m:>12} {s['mae']:>10.2f} {s['within2']:>14.0%} {s['within2_docks']:>14.0%}")
