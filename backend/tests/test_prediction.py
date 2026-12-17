import numpy as np

from app.jobs import nightly, seed_demo
from app.predict import baselines, features
from app import config


def test_features_targets_and_history_use_only_the_past(conn):
    seed_demo.seed(conn, days=9)
    first, last = conn.execute("SELECT MIN(ts), MAX(ts) FROM status_log").fetchone()
    df = features.build_from_db(conn, first, last)
    assert set(features.FEATURES) <= set(df.columns)
    one = df[df["station_id"] == "demo-00"].sort_values("ts").reset_index(drop=True)
    k = 15 // config.GRID_MIN
    assert one.loc[10, "target_d15"] == one.loc[10 + k, "bikes"] - one.loc[10, "bikes"]
    # no history feature in the first week: nothing a week earlier to average
    first_week = one[one["ts"] < one["ts"].min() + 7 * 86400 - 3600]
    assert first_week["hist_d15"].isna().all()
    later = one[one["ts"] > one["ts"].min() + 8 * 86400]
    assert later["hist_d15"].notna().any()


def test_daylight():
    noon_ny = 1797526800   # 2026-12-17 12:00 local
    midnight = noon_ny + 12 * 3600
    assert features.solar_daylight(np.array([noon_ny, midnight])).tolist() == [1, 0]


def test_poisson_placeholder():
    assert baselines.poisson_at_least_one(0) == 0
    assert 0.6 < baselines.poisson_at_least_one(1) < 0.65


def test_nightly_joins_outcomes(conn):
    conn.execute("INSERT INTO status_log VALUES ('a', 100, 3, 0, 7, 0, 0, 1, 1, 100)")
    conn.execute("INSERT INTO status_log VALUES ('a', 500, 1, 0, 9, 0, 0, 1, 1, 500)")
    conn.execute("INSERT INTO predictions (station_id, made_at, target_ts, horizon_min, pred_bikes) "
                 "VALUES ('a', 0, 600, 10, 2)")
    assert nightly.join_outcomes(conn, now=10_000) == 1
    assert tuple(conn.execute("SELECT actual_bikes, actual_docks FROM predictions").fetchone()) == (1, 9)
