"""End-to-end API tests via FastAPI TestClient (in-memory SQLite)."""
import json

import pytest

WORKOUT_PAYLOAD = {
    "data": {
        "workouts": [
            {
                "id": "API-W1",
                "name": "Outdoor Run",
                "start": "2026-07-05 11:39:13 -0700",
                "end": "2026-07-05 12:10:07 -0700",
                "duration": 1853.6,
                "distance": {"qty": 2.3, "units": "mi"},
                "activeEnergyBurned": {"qty": 286.6, "units": "kcal"},
                "avgHeartRate": {"qty": 117.8},
                "route": [
                    {"latitude": 0.0, "longitude": 0.0,
                     "timestamp": "2026-07-05 11:39:13 -0700"},
                    {"latitude": 0.03, "longitude": 0.0,
                     "timestamp": "2026-07-05 12:10:07 -0700"},
                ],
                "heartRateData": [{"date": "2026-07-05 11:39:16 -0700", "Avg": 110}],
            }
        ],
        "metrics": [],
    }
}


def test_health_endpoint_is_open(client):
    assert client.get("/api/health").json() == {"status": "ok"}


def test_access_login_serves_the_current_uncached_app_shell(client, monkeypatch, tmp_path):
    from app.main import settings

    (tmp_path / "index.html").write_text("<html>Current app shell</html>", encoding="utf-8")
    monkeypatch.setattr(settings, "static_dir", str(tmp_path))
    response = client.get("/api/access-login", params={"route": "/workouts/item?unit=mi"}, follow_redirects=False)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert "text/html" in response.headers["content-type"]
    assert response.text == "<html>Current app shell</html>"


def test_access_login_reports_a_missing_app_shell(client, monkeypatch, tmp_path):
    from app.main import settings

    monkeypatch.setattr(settings, "static_dir", str(tmp_path))
    response = client.get("/api/access-login")
    assert response.status_code == 503
    assert response.json() == {"detail": "Fit Track app shell is unavailable"}


def test_unit_preference_cookie(client, monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "gateway_read_auth", True)
    response = client.post("/api/preferences/units", json={"unit": "km"})
    assert response.status_code == 200
    assert response.json() == {"unit": "km"}
    assert response.cookies["fittrack_unit"] == "km"
    assert "Max-Age=31536000" in response.headers["set-cookie"]
    assert "SameSite=lax" in response.headers["set-cookie"]
    assert response.headers["cache-control"] == "no-store"
    assert client.post("/api/preferences/units", json={"unit": "invalid"}).status_code == 422
    secure = client.post("https://testserver/api/preferences/units", json={"unit": "mi"})
    assert "Secure" in secure.headers["set-cookie"]


def test_workout_table_preference_cookies(client, monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "gateway_read_auth", True)
    body = {"view": "power", "sort": "wkg", "order": "asc"}
    response = client.post("/api/preferences/workouts-table", json=body)
    assert response.status_code == 200
    assert response.json() == body
    assert response.cookies["fittrack_workout_view"] == "power"
    assert response.cookies["fittrack_workout_sort"] == "wkg.asc"
    assert response.headers["cache-control"] == "no-store"
    bad = {**body, "sort": "type"}
    assert client.post("/api/preferences/workouts-table", json=bad).status_code == 422


def test_unit_preference_requires_read_access(client):
    assert client.post("/api/preferences/units", json={"unit": "km"}).status_code == 401


def test_ingest_requires_token(client):
    r = client.post("/api/ingest/health-auto-export", json=WORKOUT_PAYLOAD)
    assert r.status_code == 401


def test_gateway_read_access_keeps_ingest_protected(client, monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "gateway_read_auth", True)
    assert client.get("/api/auth-mode").json() == {"gateway": True}
    assert client.get("/api/workouts").status_code == 200
    assert client.get("/api/dashboard").status_code == 200
    assert client.post("/api/ingest/health-auto-export", json=WORKOUT_PAYLOAD).status_code == 401


def test_ingest_rejects_bad_token(client):
    r = client.post(
        "/api/ingest/health-auto-export",
        json=WORKOUT_PAYLOAD,
        headers={"Authorization": "Bearer wrong"},
    )
    assert r.status_code == 401


def test_full_ingest_and_read_flow(client, auth_headers):
    r = client.post(
        "/api/ingest/health-auto-export",
        content=json.dumps(WORKOUT_PAYLOAD),
        headers={**auth_headers, "Content-Type": "application/json"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "ok"
    assert body["workouts"] == 1

    # Re-ingest identical payload -> duplicate short-circuits.
    r2 = client.post(
        "/api/ingest/health-auto-export",
        content=json.dumps(WORKOUT_PAYLOAD),
        headers={**auth_headers, "Content-Type": "application/json"},
    )
    assert r2.json()["duplicate"] is True

    # List
    lst = client.get("/api/workouts", headers=auth_headers).json()
    assert lst["total"] == 1
    assert len(lst["items"]) == 1
    assert lst["items"][0]["uuid"] == "API-W1"
    assert lst["items"][0]["has_route"] is True

    # Detail with splits + route + hr
    detail = client.get("/api/workouts/API-W1?unit=mi", headers=auth_headers).json()
    assert detail["workout_type"] == "Outdoor Run"
    assert len(detail["route"]) == 2
    assert len(detail["splits"]) >= 1
    assert len(detail["hr_series"]) == 1

    # Dashboard
    dash = client.get("/api/dashboard", headers=auth_headers).json()
    assert "workouts_7d" in dash


def test_workout_elevation_fields(client, auth_headers, db_session):
    from app.models import Workout, WorkoutRoutePoint

    payload = json.loads(json.dumps(WORKOUT_PAYLOAD))
    payload["data"]["workouts"][0]["route"][0]["altitude"] = 10.0
    payload["data"]["workouts"][0]["route"][1]["altitude"] = 40.0
    _ingest(client, auth_headers, payload)
    db_session.get(Workout, "API-W1").elevation_gain_m = 30.0
    db_session.query(WorkoutRoutePoint).filter_by(seq=1).one().elevation_m = float("nan")
    db_session.commit()

    item = client.get("/api/workouts", headers=auth_headers).json()["items"][0]
    assert item["elevation_gain_m"] == 30.0
    detail = client.get("/api/workouts/API-W1?unit=mi", headers=auth_headers).json()
    assert detail["elevation_gain_m"] == 30.0
    assert [p["elevation_m"] for p in detail["route"]] == [10.0, None]
    mi = [s["elevation_gain_m"] for s in detail["splits"] if s["unit_system"] == "mi"]
    assert abs(sum(mi) - 30.0) < 1e-6


def test_point_exclusions_are_reversible_and_survive_reingest(client, auth_headers, db_session):
    from app.models import WorkoutRoutePoint, WorkoutSample

    payload = json.loads(json.dumps(WORKOUT_PAYLOAD))
    workout = payload["data"]["workouts"][0]
    workout["route"][0]["altitude"] = 10.0
    workout["route"][1]["altitude"] = 40.0
    workout["heartRateData"][0]["date"] = workout["route"][0]["timestamp"]
    workout["heartRateData"].append(dict(workout["heartRateData"][0]))
    other = json.loads(json.dumps(workout))
    other["id"] = "API-W2"
    payload["data"]["workouts"].append(other)
    assert _ingest(client, auth_headers, payload).status_code == 200

    before = client.get("/api/workouts/API-W1?full=true", headers=auth_headers).json()
    timestamp = before["route"][0]["ts_utc"]
    url = "/api/workouts/API-W1/point-exclusions"
    edit_headers = {**auth_headers, "X-FitTrack-Edit": "1"}
    marker = {"ts_utc": timestamp}
    assert client.post(url, json=marker, headers=auth_headers).status_code == 403
    assert client.post(url, json=marker, headers={"X-FitTrack-Edit": "1"}).status_code == 401
    assert client.post(url, json={"ts_utc": "2000-01-01T00:00:00"}, headers=edit_headers).status_code == 404
    assert client.post(url, json=marker, headers=edit_headers).status_code == 201
    assert client.post(url, json=marker, headers=edit_headers).status_code == 409

    after = client.get("/api/workouts/API-W1?full=true", headers=auth_headers).json()
    assert len(after["route"]) == 1
    assert after["hr_series"] == []
    assert after["data_points"][0]["excluded"] is True
    assert after["data_points"][0]["heart_rate_bpm"] == [110, 110]
    assert all(point["matched"] for point in after["point_exclusions"])
    assert after["avg_hr"] is None
    assert after["elevation_gain_m"] is None
    assert after["splits"] == []
    assert db_session.query(WorkoutRoutePoint).count() == 4
    assert db_session.query(WorkoutSample).count() == 4
    assert client.get("/api/workouts/API-W2", headers=auth_headers).json()["point_exclusions"] == []

    workout["route"][0]["altitude"] = 12.0
    assert _ingest(client, auth_headers, payload).status_code == 200
    reingested = client.get("/api/workouts/API-W1?full=true", headers=auth_headers).json()
    assert len(reingested["route"]) == 1
    assert reingested["hr_series"] == []
    assert reingested["point_exclusions"][0]["matched"] is True

    workout["route"][0]["timestamp"] = "2026-07-05 11:39:14 -0700"
    for sample in workout["heartRateData"]:
        sample["date"] = workout["route"][0]["timestamp"]
    assert _ingest(client, auth_headers, payload).status_code == 200
    changed = client.get("/api/workouts/API-W1?full=true", headers=auth_headers).json()
    assert len(changed["route"]) == 2
    assert len(changed["hr_series"]) == 2
    assert changed["point_exclusions"][0]["matched"] is False

    assert client.post(f"{url}/restore", json=marker, headers=edit_headers).status_code == 200
    restored = client.get("/api/workouts/API-W1?full=true", headers=auth_headers).json()
    assert restored["point_exclusions"] == []
    assert not any(point["excluded"] for point in restored["data_points"])
    assert db_session.query(WorkoutRoutePoint).count() == 4
    assert db_session.query(WorkoutSample).count() == 4


def test_exclusion_uses_gps_distance_when_distance_samples_overlap(client, auth_headers):
    import pytest
    from app.geo import haversine_m

    payload = json.loads(json.dumps(WORKOUT_PAYLOAD))
    workout = payload["data"]["workouts"][0]
    workout["route"] = [
        {"latitude": 0.0, "longitude": 0.0, "timestamp": "2026-07-05 11:39:13 -0700"},
        {"latitude": 0.01, "longitude": 0.01, "timestamp": "2026-07-05 11:50:00 -0700"},
        {"latitude": 0.03, "longitude": 0.0, "timestamp": "2026-07-05 12:10:07 -0700"},
    ]
    workout["walkingAndRunningDistance"] = [
        {"qty": qty, "units": "m", "date": point["timestamp"]}
        for qty, point in zip([1000, 2000, 3000], workout["route"], strict=True)
    ]
    assert _ingest(client, auth_headers, payload).status_code == 200
    url = "/api/workouts/API-W1"
    before = client.get(f"{url}?full=true", headers=auth_headers).json()
    assert all(split["source"] == "gps" for split in before["splits"])
    marker = {"ts_utc": before["route"][1]["ts_utc"]}
    assert client.post(
        f"{url}/point-exclusions", json=marker, headers={**auth_headers, "X-FitTrack-Edit": "1"}
    ).status_code == 201
    after = client.get(url, headers=auth_headers).json()
    expected = haversine_m(0.0, 0.0, 0.03, 0.0)
    assert after["distance_m"] == pytest.approx(expected)
    split_distance = sum(split["distance_m"] for split in after["splits"] if split["unit_system"] == "km")
    assert split_distance == pytest.approx(expected)


def test_exclusion_recalculates_short_gps_distance_without_original_splits(client, auth_headers):
    import pytest
    from app.geo import haversine_m

    payload = json.loads(json.dumps(WORKOUT_PAYLOAD))
    workout = payload["data"]["workouts"][0]
    workout["route"] = [
        {"latitude": 0.0, "longitude": 0.0, "timestamp": "2026-07-05 11:39:13 -0700"},
        {"latitude": 0.0001, "longitude": 0.0001, "timestamp": "2026-07-05 11:50:00 -0700"},
        {"latitude": 0.0002, "longitude": 0.0, "timestamp": "2026-07-05 12:10:07 -0700"},
    ]
    assert _ingest(client, auth_headers, payload).status_code == 200
    url = "/api/workouts/API-W1"
    before = client.get(f"{url}?full=true", headers=auth_headers).json()
    assert before["splits"] == []
    marker = {"ts_utc": before["route"][1]["ts_utc"]}
    assert client.post(
        f"{url}/point-exclusions", json=marker, headers={**auth_headers, "X-FitTrack-Edit": "1"}
    ).status_code == 201
    after = client.get(url, headers=auth_headers).json()
    assert after["distance_m"] == pytest.approx(haversine_m(0.0, 0.0, 0.0002, 0.0))
    assert after["splits"] == []


def test_exclusion_does_not_replace_a_shortened_gps_route_with_distance_samples(client, auth_headers):
    payload = json.loads(json.dumps(WORKOUT_PAYLOAD))
    workout = payload["data"]["workouts"][0]
    workout["walkingAndRunningDistance"] = [
        {"qty": 2000, "units": "m", "date": point["timestamp"]}
        for point in workout["route"]
    ]
    assert _ingest(client, auth_headers, payload).status_code == 200
    url = "/api/workouts/API-W1"
    before = client.get(f"{url}?full=true", headers=auth_headers).json()
    assert all(split["source"] == "gps" for split in before["splits"])
    marker = {"ts_utc": before["route"][0]["ts_utc"]}
    assert client.post(
        f"{url}/point-exclusions", json=marker, headers={**auth_headers, "X-FitTrack-Edit": "1"}
    ).status_code == 201
    after = client.get(url, headers=auth_headers).json()
    assert len(after["route"]) == 1
    assert after["distance_m"] is None
    assert after["splits"] == []


def test_exclusion_rebuilds_remaining_health_distance_intervals(client, auth_headers):
    import pytest

    payload = json.loads(json.dumps(WORKOUT_PAYLOAD))
    workout = payload["data"]["workouts"][0]
    workout["route"] = []
    workout["walkingAndRunningDistance"] = [
        {"qty": 500, "units": "m", "date": "2026-07-05 11:39:13 -0700"},
        {"qty": 1000, "units": "m", "date": "2026-07-05 11:40:13 -0700"},
        {"qty": 1500, "units": "m", "date": "2026-07-05 11:41:13 -0700"},
    ]
    assert _ingest(client, auth_headers, payload).status_code == 200
    url = "/api/workouts/API-W1"
    before = client.get(f"{url}?full=true", headers=auth_headers).json()
    middle = next(point for point in before["data_points"] if point["distance_m"] == 1000)
    assert client.post(
        f"{url}/point-exclusions",
        json={"ts_utc": middle["ts_utc"]},
        headers={**auth_headers, "X-FitTrack-Edit": "1"},
    ).status_code == 201
    after = client.get(url, headers=auth_headers).json()
    assert after["distance_m"] == 2000
    first_km = next(split for split in after["splits"] if split["unit_system"] == "km")
    assert first_km["duration_sec"] == pytest.approx(120)


def test_point_exclusion_gateway_access_requires_edit_header(client, auth_headers, monkeypatch):
    from app.config import get_settings

    payload = json.loads(json.dumps(WORKOUT_PAYLOAD))
    payload["data"]["workouts"][0]["route"][0]["altitude"] = 10.0
    assert _ingest(client, auth_headers, payload).status_code == 200
    timestamp = client.get("/api/workouts/API-W1", headers=auth_headers).json()["route"][0]["ts_utc"]
    monkeypatch.setattr(get_settings(), "gateway_read_auth", True)
    url = "/api/workouts/API-W1/point-exclusions"
    body = {"ts_utc": timestamp}
    assert client.post(url, json=body).status_code == 403
    assert client.post(url, json=body, headers={"X-FitTrack-Edit": "1"}).status_code == 201


def test_ingest_rejects_malformed_json(client, auth_headers):
    r = client.post(
        "/api/ingest/health-auto-export",
        content="{not valid json",
        headers={**auth_headers, "Content-Type": "application/json"},
    )
    assert r.status_code == 400, r.text


def test_workout_404(client, auth_headers):
    assert client.get("/api/workouts/nope", headers=auth_headers).status_code == 404


def test_workouts_filter_paginate_and_types(client, auth_headers, db_session):
    from datetime import timedelta

    from app.models import Workout
    from app.timeutil import utcnow

    now = utcnow()

    def mk(uuid, wtype, day_offset):
        d = now - timedelta(days=day_offset)
        return Workout(
            uuid=uuid, workout_type=wtype, start_utc=d, end_utc=d,
            local_date=d.strftime("%Y-%m-%d"), duration_sec=600,
            has_route=False, created_utc=now, updated_utc=now,
        )

    db_session.add_all(
        [mk("w-run-0", "Run", 0), mk("w-run-1", "Run", 1), mk("w-walk-2", "Walk", 2), mk("w-walk-9", "Walk", 9)]
    )
    db_session.commit()

    # Type filter.
    r = client.get("/api/workouts?workout_type=Walk", headers=auth_headers).json()
    assert r["total"] == 2
    assert {i["uuid"] for i in r["items"]} == {"w-walk-2", "w-walk-9"}

    # Pagination: total reflects the full match; items are the page; newest first.
    r = client.get("/api/workouts?limit=2&offset=0", headers=auth_headers).json()
    assert r["total"] == 4
    assert [i["uuid"] for i in r["items"]] == ["w-run-0", "w-run-1"]
    r2 = client.get("/api/workouts?limit=2&offset=2", headers=auth_headers).json()
    assert [i["uuid"] for i in r2["items"]] == ["w-walk-2", "w-walk-9"]

    # Date range: last 3 days excludes the 9-day-old walk.
    since = (now - timedelta(days=3)).strftime("%Y-%m-%d")
    r = client.get(f"/api/workouts?date_from={since}", headers=auth_headers).json()
    assert r["total"] == 3
    assert "w-walk-9" not in {i["uuid"] for i in r["items"]}

    # Distinct types for the filter dropdown.
    assert client.get("/api/workouts/types", headers=auth_headers).json() == ["Run", "Walk"]


def test_workouts_sort_by_metric_with_missing_values_last(client, auth_headers, db_session):
    from datetime import timedelta

    from app.models import Workout
    from app.timeutil import utcnow

    now = utcnow()

    def mk(uuid, day, distance, duration, watts=None, wkg=None):
        d = now - timedelta(days=day)
        return Workout(
            uuid=uuid, workout_type="Ride", start_utc=d, end_utc=d, local_date=d.strftime("%Y-%m-%d"),
            duration_sec=duration, distance_m=distance, average_watts=watts, watts_per_kg=wkg,
            has_route=False, created_utc=now, updated_utc=now,
        )

    db_session.add_all([
        mk("slow", 0, 1000, 600, 150, 1.8),
        mk("fast", 1, 2000, 600, 200, 2.4),
        mk("none", 2, None, 600),
        mk("zero", 3, 0, 600),
    ])
    db_session.commit()

    def order(query):
        response = client.get(f"/api/workouts?{query}", headers=auth_headers)
        assert response.status_code == 200
        return [item["uuid"] for item in response.json()["items"]]

    assert order("sort=distance") == ["fast", "slow", "zero", "none"]
    assert order("sort=pace&order=asc") == ["fast", "slow", "none", "zero"]
    assert order("sort=pace&order=desc") == ["slow", "fast", "none", "zero"]
    assert order("sort=power&order=asc") == ["slow", "fast", "none", "zero"]
    assert order("sort=wkg") == ["fast", "slow", "none", "zero"]
    assert order("sort=date&order=asc") == ["zero", "none", "fast", "slow"]
    for key in ("duration", "hr", "maxhr", "cadence", "elev"):
        assert len(order(f"sort={key}")) == 4
    assert order("sort=distance&limit=2&offset=2") == ["zero", "none"]
    assert client.get("/api/workouts?sort=bogus", headers=auth_headers).status_code == 422


def test_workout_detail_prev_next_navigation(client, auth_headers, db_session):
    from datetime import timedelta

    from app.models import Workout
    from app.timeutil import utcnow

    now = utcnow()

    def mk(uuid, day_offset):
        d = now - timedelta(days=day_offset)
        return Workout(
            uuid=uuid, workout_type="Run", start_utc=d, end_utc=d,
            local_date=d.strftime("%Y-%m-%d"), duration_sec=600,
            has_route=False, created_utc=now, updated_utc=now,
        )

    # newest -> oldest: n0, n1, n2
    db_session.add_all([mk("n0", 0), mk("n1", 1), mk("n2", 2)])
    db_session.commit()

    # Middle workout links to the older one (prev) and the newer one (next).
    mid = client.get("/api/workouts/n1", headers=auth_headers).json()
    assert mid["prev_uuid"] == "n2"  # older
    assert mid["next_uuid"] == "n0"  # newer

    # Ends: newest has no newer, oldest has no older.
    newest = client.get("/api/workouts/n0", headers=auth_headers).json()
    assert newest["next_uuid"] is None
    assert newest["prev_uuid"] == "n1"
    oldest = client.get("/api/workouts/n2", headers=auth_headers).json()
    assert oldest["prev_uuid"] is None
    assert oldest["next_uuid"] == "n1"


def test_sample_indices_preserves_endpoints_and_cap():
    from app.routers import workouts as wr

    idxs = wr._sample_indices(1000, 100)
    assert len(idxs) <= 100
    assert idxs[0] == 0 and idxs[-1] == 999
    assert idxs == sorted(idxs)  # ascending, no dupes
    assert idxs == wr._sample_indices(1000, 100)  # deterministic


def test_sample_indices_noop_when_within_cap():
    from app.routers import workouts as wr

    assert wr._sample_indices(3, 500) == [0, 1, 2]
    assert wr._sample_indices(0, 500) == []
    assert wr._sample_indices(2, 1) == [0]


def _ingest(client, auth_headers, payload=WORKOUT_PAYLOAD):
    return client.post(
        "/api/ingest/health-auto-export",
        content=json.dumps(payload),
        headers={**auth_headers, "Content-Type": "application/json"},
    )


def test_workout_detail_downsamples_and_full_opt_in(client, auth_headers, monkeypatch):
    from app.routers import workouts as wr

    assert _ingest(client, auth_headers).status_code == 200
    monkeypatch.setattr(wr, "MAX_ROUTE_POINTS", 1)  # force downsampling of the 2-point route

    d = client.get("/api/workouts/API-W1?unit=mi", headers=auth_headers).json()
    assert d["route_total"] == 2
    assert d["route_downsampled"] is True
    assert len(d["route"]) == 1

    full = client.get("/api/workouts/API-W1?full=true", headers=auth_headers).json()
    assert len(full["route"]) == 2
    assert full["route_downsampled"] is False


def test_workout_detail_is_one_moment_during_an_import(
    client, auth_headers, db_session, tmp_path, monkeypatch
):
    import sqlite3

    from app.db import open_engine
    from app.routers import workouts as wr
    from sqlalchemy.orm import Session

    assert _ingest(client, auth_headers).status_code == 200
    db_session.commit()
    path = tmp_path / "fit.db"
    db_session.get_bind().raw_connection().driver_connection.execute("VACUUM INTO ?", (str(path),))
    writer = sqlite3.connect(path)
    writer.execute("PRAGMA journal_mode = WAL")
    monkeypatch.setattr(wr, "MAX_ROUTE_POINTS", 1)
    original = wr._sample_indices

    # The importer commits between the read of the ids and the read of the rows, and SQLite reuses the ids.
    def replace_points(n, cap):
        writer.execute("UPDATE workout_route_points SET lat = 77")
        writer.commit()
        return original(n, cap)

    monkeypatch.setattr(wr, "_sample_indices", replace_points)
    engine = open_engine(path)
    with Session(engine) as session:
        detail = wr.get_workout("API-W1", full=False, db=session, _token=None)
    engine.dispose()
    writer.close()
    assert detail.route_total == 2
    assert [point.lat for point in detail.route] == [0.0]


def test_workout_detail_returns_both_unit_splits(client, auth_headers):
    assert _ingest(client, auth_headers).status_code == 200

    d = client.get("/api/workouts/API-W1", headers=auth_headers).json()
    assert len(d["splits"]) >= 2
    units = {s["unit_system"] for s in d["splits"]}
    assert units == {"mi", "km"}  # both unit systems returned; client selects locally


def test_ingest_rejects_oversized_payload(client, auth_headers):
    from app.config import get_settings

    get_settings().max_ingest_bytes = 10  # tiny cap; any real payload exceeds it
    try:
        r = _ingest(client, auth_headers)
        assert r.status_code == 413, r.text
    finally:
        get_settings().max_ingest_bytes = 64 * 1024 * 1024


def test_ingest_streams_and_caps_body_without_content_length(client, auth_headers):
    """A chunked upload (no Content-Length) must still be capped by the streaming
    guard, not buffered unbounded into memory."""
    from app.config import get_settings

    def _body():
        # Yielding chunks makes httpx use chunked transfer encoding (no
        # Content-Length header), so only the stream-side cap can reject it.
        for _ in range(50):
            yield b"x" * 1000

    get_settings().max_ingest_bytes = 100
    try:
        r = client.post(
            "/api/ingest/health-auto-export",
            content=_body(),
            headers={**auth_headers, "Content-Type": "application/json"},
        )
        assert r.status_code == 413, r.text
    finally:
        get_settings().max_ingest_bytes = 64 * 1024 * 1024


def test_dashboard_trends_are_windowed(client, auth_headers, db_session):
    from datetime import timedelta

    from app.models import Workout
    from app.timeutil import utcnow

    now = utcnow()
    recent, old = now - timedelta(days=1), now - timedelta(days=30)
    # Two workouts on the same recent day must count as one active day.
    recent2 = recent - timedelta(hours=3)
    db_session.add_all(
        [
            Workout(
                uuid="recent", workout_type="Walk", start_utc=recent, end_utc=recent,
                local_date=recent.strftime("%Y-%m-%d"), duration_sec=600,
                has_route=False, created_utc=now, updated_utc=now,
            ),
            Workout(
                uuid="recent2", workout_type="Run", start_utc=recent2, end_utc=recent2,
                local_date=recent.strftime("%Y-%m-%d"), duration_sec=900,
                has_route=False, created_utc=now, updated_utc=now,
            ),
            Workout(
                uuid="old", workout_type="Walk", start_utc=old, end_utc=old,
                local_date=old.strftime("%Y-%m-%d"), duration_sec=600,
                has_route=False, created_utc=now, updated_utc=now,
            ),
        ]
    )
    db_session.commit()

    dash = client.get("/api/dashboard", headers=auth_headers).json()
    assert dash["workouts_7d"] == 1  # two same-day workouts count as one active day
    dates = [p["local_date"] for p in dash["weekly_minutes"]]
    assert recent.strftime("%Y-%m-%d") in dates
    assert old.strftime("%Y-%m-%d") not in dates
    assert len(dates) == 7


def test_dashboard_uses_the_requested_week_and_pads_every_day(client, auth_headers, db_session):
    from datetime import datetime

    from app.models import Workout
    from app.timeutil import utcnow

    now = utcnow()

    def mk(uuid, day, seconds):
        moment = datetime.fromisoformat(f"{day}T18:00:00")
        return Workout(uuid=uuid, workout_type="Ride", start_utc=moment, end_utc=moment, local_date=day,
                       duration_sec=seconds, active_energy_kcal=100, has_route=False, created_utc=now, updated_utc=now)

    db_session.add_all([
        mk("sun-before", "2026-11-08", 600), mk("mon", "2026-11-09", 600), mk("mon2", "2026-11-09", 300),
        mk("fri", "2026-11-13", 1200), mk("next-mon", "2026-11-16", 600),
    ])
    db_session.commit()
    week = client.get("/api/dashboard?week_from=2026-11-09&week_to=2026-11-15", headers=auth_headers).json()
    assert week["workouts_7d"] == 2
    assert week["minutes_7d"] == 35
    assert week["active_kcal_7d"] == 300
    assert [(p["local_date"], p["value"]) for p in week["weekly_minutes"]] == [
        ("2026-11-09", 15), ("2026-11-10", 0), ("2026-11-11", 0), ("2026-11-12", 0),
        ("2026-11-13", 20), ("2026-11-14", 0), ("2026-11-15", 0),
    ]
    for bad in ("week_from=2026-11-09&week_to=2026-11-20", "week_from=nope", "week_from=2026-11-15&week_to=2026-11-09"):
        assert client.get(f"/api/dashboard?{bad}", headers=auth_headers).status_code == 422


@pytest.mark.parametrize(
    ("duration", "display_seconds"),
    [(2427.0, 2427), (61.5, 62), (61.49999999999999, 61), (3599.8, 3600), (0.0, 0)],
)
def test_dashboard_duration_matches_workout_detail(client, auth_headers, db_session, duration, display_seconds):
    from datetime import timedelta

    from app.models import Workout
    from app.timeutil import utcnow

    now = utcnow()
    start = now - timedelta(days=1)
    day = start.strftime("%Y-%m-%d")
    db_session.add(
        Workout(
            uuid="duration-precision", workout_type="Indoor Cycling", start_utc=start, end_utc=start,
            local_date=day, duration_sec=duration, has_route=False, created_utc=now, updated_utc=now,
        )
    )
    db_session.commit()

    detail = client.get("/api/workouts/duration-precision", headers=auth_headers).json()
    dash = client.get("/api/dashboard", headers=auth_headers).json()
    daily = next(point for point in dash["weekly_minutes"] if point["local_date"] == day)

    assert detail["duration_sec"] == duration
    assert daily["value"] * 60 == pytest.approx(display_seconds)
    assert dash["minutes_7d"] * 60 == pytest.approx(display_seconds)


def test_dashboard_duration_totals_sum_workouts_before_rounding(client, auth_headers, db_session):
    from datetime import timedelta

    from app.models import Workout
    from app.timeutil import utcnow

    now = utcnow()
    first_day, second_day = now - timedelta(days=1), now - timedelta(days=2)
    for uuid, start, duration in [
        ("one", first_day, 2427.4),
        ("two", first_day, 61.1),
        ("three", second_day, 33.2),
    ]:
        db_session.add(
            Workout(
                uuid=uuid, workout_type="Indoor Cycling", start_utc=start, end_utc=start,
                local_date=start.strftime("%Y-%m-%d"), duration_sec=duration, has_route=False,
                created_utc=now, updated_utc=now,
            )
        )
    db_session.commit()

    dash = client.get("/api/dashboard", headers=auth_headers).json()
    by_day = {point["local_date"]: point["value"] * 60 for point in dash["weekly_minutes"]}
    assert by_day[first_day.strftime("%Y-%m-%d")] == pytest.approx(2489)
    assert by_day[second_day.strftime("%Y-%m-%d")] == pytest.approx(33)
    assert dash["minutes_7d"] * 60 == pytest.approx(2522)


def test_dashboard_vo2max_band_and_trend(client, auth_headers, db_session, monkeypatch):
    from datetime import date, timedelta

    from app.models import DailyMetric
    from app.routers import dashboard
    from app.timeutil import utcnow

    now = utcnow()
    recent = (now - timedelta(days=2)).strftime("%Y-%m-%d")
    old = (now - timedelta(days=400)).strftime("%Y-%m-%d")
    db_session.add_all(
        [
            DailyMetric(metric_type="vo2_max", local_date=recent, value=38.8, unit="ml/kg/min", updated_utc=now),
            DailyMetric(metric_type="vo2_max", local_date=old, value=30.0, unit="ml/kg/min", updated_utc=now),
        ]
    )
    db_session.commit()

    class _S:
        athlete_birth_date = date(1970, 9, 20)
        athlete_sex = "male"

    monkeypatch.setattr(dashboard, "get_settings", lambda: _S())
    monkeypatch.setattr(dashboard.vo2max, "age_on", lambda bd, on=None: 55)

    dash = client.get("/api/dashboard", headers=auth_headers).json()
    assert dash["latest_vo2max"] == 38.8
    assert dash["vo2max_band"]["category"] == "Good"
    assert dash["vo2max_band"]["next_at"] == 41.0
    # 400-day-old point is outside the 365-day window.
    trend_dates = [p["local_date"] for p in dash["vo2max_trend"]]
    assert recent in trend_dates
    assert old not in trend_dates


def test_dashboard_vo2max_band_omitted_when_profile_unset(client, auth_headers, db_session):
    from datetime import timedelta

    from app.models import DailyMetric
    from app.timeutil import utcnow

    recent = (utcnow() - timedelta(days=1)).strftime("%Y-%m-%d")
    db_session.add(
        DailyMetric(
            metric_type="vo2_max", local_date=recent, value=42.0, unit="ml/kg/min", updated_utc=utcnow()
        )
    )
    db_session.commit()

    # Default test settings have no athlete profile -> no interpretation.
    dash = client.get("/api/dashboard", headers=auth_headers).json()
    assert dash["latest_vo2max"] == 42.0
    assert dash["vo2max_band"] is None


def test_dashboard_sleep_band_and_trend(client, auth_headers, db_session):
    from datetime import timedelta

    from app.models import DailyMetric
    from app.timeutil import utcnow

    now = utcnow()
    recent = (now - timedelta(days=1)).strftime("%Y-%m-%d")
    old = (now - timedelta(days=40)).strftime("%Y-%m-%d")
    db_session.add_all(
        [
            DailyMetric(metric_type="sleep_asleep_hours", local_date=recent, value=7.5, unit="hr", updated_utc=now),
            DailyMetric(metric_type="sleep_asleep_hours", local_date=old, value=6.0, unit="hr", updated_utc=now),
        ]
    )
    db_session.commit()

    dash = client.get("/api/dashboard", headers=auth_headers).json()
    assert dash["latest_sleep_hours"] == 7.5
    assert dash["sleep_band"]["category"] == "Excellent"
    assert dash["sleep_band"]["category_index"] == 3
    # 40-day-old point is outside the 30-day sleep window.
    trend_dates = [p["local_date"] for p in dash["sleep_trend"]]
    assert recent in trend_dates
    assert old not in trend_dates


def test_dashboard_steps_trend(client, auth_headers, db_session):
    from datetime import timedelta

    from app.models import DailyMetric
    from app.timeutil import utcnow

    now = utcnow()
    recent = (now - timedelta(days=1)).strftime("%Y-%m-%d")
    old = (now - timedelta(days=40)).strftime("%Y-%m-%d")
    db_session.add_all(
        [
            DailyMetric(metric_type="step_count", local_date=recent, value=8200.0, unit="count", updated_utc=now),
            DailyMetric(metric_type="step_count", local_date=old, value=5000.0, unit="count", updated_utc=now),
        ]
    )
    db_session.commit()

    dash = client.get("/api/dashboard", headers=auth_headers).json()
    # latest = most recent day with data; stored float is rounded to an int.
    assert dash["latest_steps"] == 8200
    assert dash["latest_steps_date"] == recent
    # 40-day-old point is outside the 30-day steps window.
    trend_dates = [p["local_date"] for p in dash["steps_trend"]]
    assert recent in trend_dates
    assert old not in trend_dates


def test_dashboard_steps_summed_from_ingest(client, auth_headers):
    """Intraday step points (multiple per day, mixed sources) sum into the
    dashboard's daily total rather than showing a single point's count."""
    from datetime import timedelta

    from app.timeutil import utcnow

    day = (utcnow() - timedelta(days=1)).strftime("%Y-%m-%d")
    payload = {
        "data": {
            "workouts": [],
            "metrics": [
                {
                    "name": "step_count",
                    "units": "count",
                    "data": [
                        {"date": f"{day} 08:00:00 -0700", "qty": 5000, "source": "iPhone"},
                        {"date": f"{day} 12:00:00 -0700", "qty": 4000, "source": "Apple Watch"},
                        {"date": f"{day} 18:00:00 -0700", "qty": 1234, "source": "Apple Watch|iPhone"},
                    ],
                }
            ],
        }
    }
    assert _ingest(client, auth_headers, payload=payload).status_code == 200

    dash = client.get("/api/dashboard", headers=auth_headers).json()
    same_day = [p for p in dash["steps_trend"] if p["local_date"] == day]
    # One aggregated point summing every intraday count (not the last, not the max).
    assert len(same_day) == 1
    assert same_day[0]["value"] == 10234
    assert dash["latest_steps"] == 10234
    assert dash["latest_steps_date"] == day


def test_dashboard_steps_block_avg7(client, auth_headers, db_session):
    """steps_avg7_trend is a stepped 7-day *block* average anchored to today: the
    most recent 7 days form one block, the prior 7 another, etc. Every day in a
    block reports that block's mean over the days that have data."""
    from datetime import timedelta

    from app.models import DailyMetric
    from app.timeutil import utcnow

    now = utcnow()
    # 8 consecutive days ending yesterday, values 1000..8000.
    days = [(now - timedelta(days=8 - i)).strftime("%Y-%m-%d") for i in range(8)]
    values = [1000, 2000, 3000, 4000, 5000, 6000, 7000, 8000]
    db_session.add_all(
        [
            DailyMetric(metric_type="step_count", local_date=d, value=float(v), unit="count", updated_utc=now)
            for d, v in zip(days, values, strict=True)
        ]
    )
    db_session.commit()

    dash = client.get("/api/dashboard", headers=auth_headers).json()
    avg = {p["local_date"]: p["value"] for p in dash["steps_avg7_trend"]}
    # Block 0 = today back through today-6, so today-1..today-6 (values 3000..8000)
    # → mean 5500. Every day in the block reports the same value.
    assert avg[days[7]] == 5500  # today-1
    assert avg[days[6]] == 5500  # today-2
    # Block 1 = today-7 back through today-13, so today-7 (2000) + today-8 (1000)
    # → mean 1500.
    assert avg[days[1]] == 1500  # today-7
    assert avg[days[0]] == 1500  # today-8
    # One average point per steps point, and the series is padded to the window.
    assert len(dash["steps_avg7_trend"]) == len(dash["steps_trend"]) == 30


def test_dashboard_steps_trend_padded_to_window(client, auth_headers, db_session):
    """The steps trend is padded to a contiguous 30-day window (newest last);
    days without data are gaps (value=None)."""
    from datetime import timedelta

    from app.models import DailyMetric
    from app.timeutil import utcnow

    now = utcnow()
    recent = (now - timedelta(days=1)).strftime("%Y-%m-%d")
    db_session.add(
        DailyMetric(metric_type="step_count", local_date=recent, value=8200.0, unit="count", updated_utc=now)
    )
    db_session.commit()

    dash = client.get("/api/dashboard", headers=auth_headers).json()
    trend = dash["steps_trend"]
    assert len(trend) == 30
    # Newest day is today; oldest is 29 days back; dates are contiguous.
    assert trend[-1]["local_date"] == now.strftime("%Y-%m-%d")
    assert trend[0]["local_date"] == (now - timedelta(days=29)).strftime("%Y-%m-%d")
    by_date = {p["local_date"]: p["value"] for p in trend}
    assert by_date[recent] == 8200
    # A day with no data is present but null (a gap).
    assert by_date[now.strftime("%Y-%m-%d")] is None


def test_dashboard_workout_days_within_window(client, auth_headers, db_session):
    """workout_days lists distinct workout dates inside the 30-day steps window
    and excludes older workouts."""
    from datetime import timedelta

    from app.models import Workout
    from app.timeutil import utcnow

    now = utcnow()
    recent = now - timedelta(days=2)
    old = now - timedelta(days=45)
    recent_day = recent.strftime("%Y-%m-%d")
    old_day = old.strftime("%Y-%m-%d")
    db_session.add_all(
        [
            Workout(uuid="w-recent-1", workout_type="run", start_utc=recent, end_utc=recent,
                    local_date=recent_day, created_utc=now, updated_utc=now),
            # Second workout the same day must not duplicate the date.
            Workout(uuid="w-recent-2", workout_type="walk", start_utc=recent, end_utc=recent,
                    local_date=recent_day, created_utc=now, updated_utc=now),
            Workout(uuid="w-old", workout_type="run", start_utc=old, end_utc=old, local_date=old_day,
                    created_utc=now, updated_utc=now),
        ]
    )
    db_session.commit()

    dash = client.get("/api/dashboard", headers=auth_headers).json()
    assert dash["workout_days"].count(recent_day) == 1
    assert old_day not in dash["workout_days"]


def test_dashboard_last_ingest_utc(client, auth_headers, db_session):
    """last_ingest_utc reports the newest *processed* ingest; unprocessed events
    (failed mid-persist) are ignored, and it is null before any ingest."""
    from datetime import timedelta

    from app.models import RawIngestEvent
    from app.timeutil import utcnow

    assert client.get("/api/dashboard", headers=auth_headers).json()["last_ingest_utc"] is None

    now = utcnow()
    older = now - timedelta(hours=6)
    newest = now - timedelta(minutes=10)
    db_session.add_all(
        [
            RawIngestEvent(source="test", received_utc=older, payload_hash="h1", payload_json="{}",
                           status="processed", processed_utc=older),
            RawIngestEvent(source="test", received_utc=newest, payload_hash="h2", payload_json="{}",
                           status="processed", processed_utc=newest),
            # Newer, but never finished processing -> must not win.
            RawIngestEvent(source="test", received_utc=now, payload_hash="h3", payload_json="{}",
                           status="received"),
        ]
    )
    db_session.commit()

    dash = client.get("/api/dashboard", headers=auth_headers).json()
    assert dash["last_ingest_utc"].startswith(newest.replace(microsecond=0).isoformat()[:16])


def test_token_last_used_not_rewritten_within_window(client, auth_headers, db_session):
    from datetime import timedelta

    from app.models import ApiToken
    from app.timeutil import utcnow

    tok = db_session.query(ApiToken).one()
    recent = utcnow() - timedelta(minutes=5)
    tok.last_used_utc = recent
    db_session.commit()

    assert client.get("/api/workouts", headers=auth_headers).status_code == 200
    db_session.refresh(tok)
    assert tok.last_used_utc == recent  # within debounce window -> no rewrite


def test_token_last_used_refreshes_when_stale(client, auth_headers, db_session):
    from datetime import timedelta

    from app.models import ApiToken
    from app.timeutil import utcnow

    tok = db_session.query(ApiToken).one()
    stale = utcnow() - timedelta(hours=2)
    tok.last_used_utc = stale
    db_session.commit()

    assert client.get("/api/workouts", headers=auth_headers).status_code == 200
    db_session.refresh(tok)
    assert tok.last_used_utc > stale  # stale -> refreshed


class _NoneResult:
    """Stand-in Result whose scalar_one_or_none() reports 'no existing row'."""

    def scalar_one_or_none(self):
        return None


def test_concurrent_duplicate_ingest_is_idempotent(client, auth_headers, db_session, monkeypatch):
    from app.models import RawIngestEvent
    from app.normalize import payload_hash
    from app.timeutil import utcnow

    raw = json.dumps(WORKOUT_PAYLOAD)
    digest = payload_hash(raw)
    # A concurrent request already committed this payload.
    db_session.add(
        RawIngestEvent(
            source="health_auto_export", received_utc=utcnow(),
            payload_hash=digest, payload_json=raw, status="received",
        )
    )
    db_session.commit()

    # Force only the ingest duplicate-check SELECT to miss (as it would in a race),
    # so the handler attempts an INSERT that violates the unique payload_hash.
    real_execute = db_session.execute

    def fake_execute(stmt, *a, **k):
        if "raw_ingest_events" in str(stmt):
            return _NoneResult()
        return real_execute(stmt, *a, **k)

    monkeypatch.setattr(db_session, "execute", fake_execute)
    r = _ingest(client, auth_headers)
    monkeypatch.undo()

    assert r.status_code == 200, r.text
    assert r.json()["duplicate"] is True


def test_received_event_is_reprocessed(client, auth_headers, db_session):
    """A prior request that crashed mid-persist leaves status='received'; a retry
    of the same payload must reprocess it (not silently skip)."""
    from app.models import RawIngestEvent, Workout
    from app.normalize import payload_hash
    from app.timeutil import utcnow

    raw = json.dumps(WORKOUT_PAYLOAD)
    db_session.add(
        RawIngestEvent(
            source="health_auto_export", received_utc=utcnow(),
            payload_hash=payload_hash(raw), payload_json=raw, status="received",
        )
    )
    db_session.commit()
    assert db_session.query(Workout).count() == 0

    r = _ingest(client, auth_headers)
    assert r.status_code == 200, r.text
    assert r.json()["duplicate"] is False
    assert r.json()["workouts"] == 1
    assert db_session.query(Workout).count() == 1

def test_weight_endpoints_require_auth_header_and_valid_values(client, auth_headers):
    assert client.get("/api/profile/weight").status_code == 401
    assert client.get("/api/profile/weight", headers=auth_headers).json() == {"weight_kg": None}
    edit = {**auth_headers, "X-FitTrack-Edit": "1"}
    assert client.put("/api/profile/weight", json={"weight_kg": 84.2}, headers=auth_headers).status_code == 403
    unauthenticated = client.put("/api/profile/weight", json={"weight_kg": 84.2}, headers={"X-FitTrack-Edit": "1"})
    assert unauthenticated.status_code == 401
    for bad in (0, -5, 400, "nan"):
        assert client.put("/api/profile/weight", json={"weight_kg": bad}, headers=edit).status_code == 422
    assert client.put("/api/profile/weight", json={"weight_kg": 84.2}, headers=edit).json() == {"weight_kg": 84.2}
    assert client.put("/api/profile/weight", json={"weight_kg": 83.5}, headers=edit).json() == {"weight_kg": 83.5}
    assert client.get("/api/profile/weight", headers=auth_headers).json() == {"weight_kg": 83.5}
