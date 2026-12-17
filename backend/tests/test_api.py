import pytest
from fastapi.testclient import TestClient


@pytest.fixture(scope="module")
def client(demo_db):
    from app.main import app
    with TestClient(app) as c:
        yield c


def test_training_report(demo_db):
    _, report = demo_db
    assert report["status"] == "trained" and report["promoted"]
    assert set(report["scores"]["model"]) == {15, 30, 45, 60}


def test_health(client):
    r = client.get("/api/health").json()
    assert r["stations"] == 16 and r["model_version"] != "baseline"


def test_stations_etag(client):
    url = "/api/stations?lat=40.75&lon=-73.99&radius_m=600"
    r = client.get(url)
    assert r.status_code == 200 and r.json()["stations"]
    r2 = client.get(url, headers={"If-None-Match": r.headers["etag"]})
    assert r2.status_code == 304 and r2.content == b""


@pytest.mark.parametrize("path,keys", [("bike", ["pickup"]), ("dock", ["dropoff"]), ("plan", ["pickup", "dropoff"])])
def test_recommend_paths(client, path, keys):
    r = client.get("/api/recommend", params={"path": path, "from_lat": 40.746, "from_lon": -73.994,
                                             "to_lat": 40.756, "to_lon": -73.981, "device_id": "device-xyz-1"})
    assert r.status_code == 200
    body = r.json()
    for k in keys:
        assert 3 <= len(body[k]) <= 5
        s = body[k][0]
        assert 0 <= s["at_arrival"]["p_dock"] <= 1 and s["prediction_id"] > 0


def test_dock_path_needs_destination(client):
    r = client.get("/api/recommend", params={"path": "dock", "from_lat": 40.746, "from_lon": -73.994})
    assert r.status_code == 400


def test_events_round_locations(client, demo_db):
    conn, _ = demo_db
    r = client.post("/api/events", json={"device_id": "device-xyz-1", "type": "search", "path": "dock",
                                         "payload": {"from_lat": 40.7461234, "from_lon": -73.9937777}})
    assert r.status_code == 201
    row = conn.execute("SELECT payload_json FROM events WHERE event_id=?", (r.json()["event_id"],)).fetchone()
    assert '"from_lat": 40.746' in row[0] and "40.7461" not in row[0]


def test_feedback(client):
    ok = client.post("/api/feedback", json={"device_id": "device-xyz-1", "path": "dock", "station_id": "demo-01",
                                            "outcome": "no", "detail": "It was full"})
    assert ok.status_code == 201
    bad = client.post("/api/feedback", json={"device_id": "device-xyz-1", "path": "dock", "outcome": "maybe"})
    assert bad.status_code == 422


def test_bad_feedback_lowers_reliability(client, demo_db):
    conn, _ = demo_db
    from app import recommend
    before = recommend.reliability(conn, ["demo-02"])["demo-02"]
    for _ in range(4):
        client.post("/api/feedback", json={"device_id": "device-xyz-1", "path": "dock", "station_id": "demo-02",
                                           "outcome": "no", "detail": "Broken docks"})
    assert recommend.reliability(conn, ["demo-02"])["demo-02"] < before
