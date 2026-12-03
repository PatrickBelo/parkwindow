"""C3 API endpoints I-1, I-2, I-4 and the web page."""

from __future__ import annotations

import time as clock
from datetime import date, datetime

import pytest
from fastapi.testclient import TestClient

from parkwindow import db
from parkwindow.api.app import app, get_conn
from parkwindow.pipeline.accuracy import approve_model, score_model
from parkwindow.pipeline.forecast import run_forecast
from parkwindow.pipeline.ingestion import run_ingestion
from parkwindow.pipeline.sources import SyntheticSource

ME = {"X-Device-Token": "device-token-me"}
SOMEONE_ELSE = {"X-Device-Token": "device-token-other"}
CLASS = {
    "weekday": 2,
    "start_time": "11:00",
    "building": "Engineering East",
    "preferred_facility": "garage_1",
    "drive_minutes": 25,
    "walk_minutes": 8,
}


@pytest.fixture
def client(tmp_path):
    path = tmp_path / "api.db"
    setup = db.connect(path)
    run_ingestion(setup, SyntheticSource(42), datetime(2026, 10, 26), datetime(2026, 11, 28))
    model = run_forecast(setup, date(2026, 11, 20))
    score_model(setup, model.id)
    approve_model(setup, model.id, "Patrick Belo")
    setup.close()

    def test_conn():
        conn = db.connect(path)
        try:
            yield conn
        finally:
            conn.close()

    app.dependency_overrides[get_conn] = test_conn
    yield TestClient(app)
    app.dependency_overrides.clear()


def add_class(client, headers=ME, **changes):
    response = client.post("/v1/schedule-entries", json={**CLASS, **changes}, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def test_web_app_is_served(client) -> None:
    response = client.get("/")
    assert response.status_code == 200
    assert "ParkWindow" in response.text


def test_requests_without_a_device_token_are_refused(client) -> None:
    assert client.get("/v1/schedule-entries").status_code == 401
    assert client.get("/v1/schedule-entries", headers={"X-Device-Token": "x"}).status_code == 401


def test_fr01_added_class_is_listed_for_its_device_only(client) -> None:
    created = add_class(client)
    assert created["label"] == "Wednesday 11:00 AM, Engineering East"

    mine = client.get("/v1/schedule-entries", headers=ME).json()
    assert [e["id"] for e in mine] == [created["id"]]
    assert client.get("/v1/schedule-entries", headers=SOMEONE_ELSE).json() == []


@pytest.mark.parametrize(
    "change",
    [{"weekday": 5}, {"drive_minutes": 0}, {"walk_minutes": 90}, {"building": ""},
     {"preferred_facility": "garage_3"}, {"start_time": "25:00"}],
)
def test_fr01_invalid_classes_are_rejected(client, change) -> None:
    response = client.post("/v1/schedule-entries", json={**CLASS, **change}, headers=ME)
    assert response.status_code == 422


def test_fr10_each_upcoming_entry_shows_a_recommendation(client) -> None:
    for start in ("09:00", "11:00", "13:00"):
        add_class(client, start_time=start)
    for e in client.get("/v1/schedule-entries", headers=ME).json():
        rec = client.get(f"/v1/recommendations/{e['id']}", headers=ME)
        assert rec.status_code == 200
        body = rec.json()
        assert body["depart_by"].endswith(("AM", "PM"))
        assert body["advisory"].startswith("Forecasts are advisory")


def test_another_devices_class_is_not_found(client) -> None:
    created = add_class(client)
    assert client.get(f"/v1/recommendations/{created['id']}", headers=SOMEONE_ELSE).status_code == 404


def test_class_outside_forecast_window_returns_422_with_reason(client) -> None:
    created = add_class(client, start_time="06:30")
    response = client.get(f"/v1/recommendations/{created['id']}", headers=ME)
    assert response.status_code == 422
    assert "7:00 AM to 3:00 PM" in response.json()["detail"]


def test_no_approved_model_returns_503(client, tmp_path) -> None:
    empty = tmp_path / "empty.db"
    db.connect(empty).close()

    def empty_conn():
        conn = db.connect(empty)
        try:
            yield conn
        finally:
            conn.close()

    app.dependency_overrides[get_conn] = empty_conn
    created = add_class(client)
    assert client.get(f"/v1/recommendations/{created['id']}", headers=ME).status_code == 503


def test_nfr01_recommendation_returns_within_3_seconds(client) -> None:
    created = add_class(client)
    started = clock.perf_counter()
    response = client.get(f"/v1/recommendations/{created['id']}", headers=ME)
    assert response.status_code == 200
    assert clock.perf_counter() - started < 3.0


def test_nfr05_delete_me_removes_all_entries_and_recommendations(client, tmp_path) -> None:
    created = add_class(client)
    client.get(f"/v1/recommendations/{created['id']}", headers=ME)
    other = add_class(client, headers=SOMEONE_ELSE)

    assert client.delete("/v1/me", headers=ME).status_code == 204
    assert client.get("/v1/schedule-entries", headers=ME).json() == []
    assert [e["id"] for e in client.get("/v1/schedule-entries", headers=SOMEONE_ELSE).json()] == [other["id"]]

    conn = db.connect(tmp_path / "api.db")
    leftover = conn.execute(
        "SELECT COUNT(*) FROM recommendations WHERE entry_id = ?", (created["id"],)
    ).fetchone()[0]
    assert leftover == 0
