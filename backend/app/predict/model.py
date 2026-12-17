"""LightGBM models: per horizon, one regressor for the change in bikes and two classifiers for
"at least 1 open dock" and "at least 1 bike". Saved together as one bundle file."""
from __future__ import annotations

import json
import pickle
import sqlite3
import time
from dataclasses import dataclass, field
from pathlib import Path

import lightgbm as lgb
import numpy as np
import pandas as pd

from .. import config
from .features import FEATURES

REG_PARAMS = dict(n_estimators=400, learning_rate=0.05, num_leaves=63, min_child_samples=50,
                  subsample=0.8, subsample_freq=1, colsample_bytree=0.8, verbose=-1)
CLF_PARAMS = dict(n_estimators=300, learning_rate=0.05, num_leaves=63, min_child_samples=50,
                  subsample=0.8, subsample_freq=1, colsample_bytree=0.8, verbose=-1)


@dataclass
class Bundle:
    version: str
    station_codes: dict[str, int]
    reg: dict[int, lgb.LGBMRegressor] = field(default_factory=dict)
    clf_dock: dict[int, object] = field(default_factory=dict)   # LGBMClassifier, or a float if only one class
    clf_bike: dict[int, object] = field(default_factory=dict)
    use_model: dict[int, bool] = field(default_factory=dict)    # per horizon: did it beat the baselines?
    metrics: dict = field(default_factory=dict)
    train_until: int = 0


def station_codes(stations: list[str]) -> dict[str, int]:
    return {s: i for i, s in enumerate(sorted(stations))}


def _X(df: pd.DataFrame) -> pd.DataFrame:
    X = df[FEATURES].astype(float).copy()
    X["station_code"] = X["station_code"].astype(int).astype("category")
    return X


def _fit_clf(X, y):
    y = y.astype(int)
    if y.nunique() < 2:
        return float(y.iloc[0])
    return lgb.LGBMClassifier(**CLF_PARAMS).fit(X, y)


def _proba(clf, X) -> np.ndarray:
    if isinstance(clf, float):
        return np.full(len(X), clf)
    return clf.predict_proba(X)[:, 1]


def train(frame: pd.DataFrame, codes: dict[str, int], version: str | None = None) -> Bundle:
    b = Bundle(version=version or time.strftime("v%Y%m%d-%H%M"), station_codes=codes,
               train_until=int(frame["ts"].max()))
    for h in config.HORIZONS:
        d = frame.dropna(subset=[f"target_d{h}"])
        X = _X(d)
        b.reg[h] = lgb.LGBMRegressor(**REG_PARAMS).fit(X, d[f"target_d{h}"])
        b.clf_dock[h] = _fit_clf(X, d[f"future_docks{h}"] >= 1)
        b.clf_bike[h] = _fit_clf(X, d[f"future_bikes{h}"] >= 1)
        b.use_model[h] = True
    return b


def predict(b: Bundle, df: pd.DataFrame) -> pd.DataFrame:
    """Per row: predicted change in bikes, and P(>=1 dock), P(>=1 bike), for each horizon."""
    df = df.copy()
    df["station_code"] = df["station_id"].map(b.station_codes).fillna(-1).astype(int)
    X = _X(df)
    out = pd.DataFrame(index=df.index)
    for h in config.HORIZONS:
        out[f"pred_d{h}"] = b.reg[h].predict(X)
        out[f"p_dock{h}"] = _proba(b.clf_dock[h], X)
        out[f"p_bike{h}"] = _proba(b.clf_bike[h], X)
    return out


def save(b: Bundle, conn: sqlite3.Connection, live: bool) -> Path:
    config.MODEL_DIR.mkdir(parents=True, exist_ok=True)
    path = config.MODEL_DIR / f"{b.version}.pkl"
    with open(path, "wb") as f:
        pickle.dump(b, f)
    m = b.metrics.get("model", {})
    conn.execute("INSERT OR REPLACE INTO models VALUES (?,?,?,?,?,?)",
                 (b.version, int(time.time()), b.train_until,
                  json.dumps({h: v["mae"] for h, v in m.items()}),
                  json.dumps({h: v["within2"] for h, v in m.items()}), int(live)))
    if live:
        conn.execute("UPDATE models SET is_live = (model_version = ?)", (b.version,))
    conn.commit()
    return path


def load_live(conn: sqlite3.Connection) -> Bundle | None:
    row = conn.execute("SELECT model_version FROM models WHERE is_live=1").fetchone()
    if not row:
        return None
    path = config.MODEL_DIR / f"{row[0]}.pkl"
    if not path.exists():
        return None
    with open(path, "rb") as f:
        return pickle.load(f)
