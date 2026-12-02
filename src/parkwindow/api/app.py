"""C3 API layer.

Run with:  uvicorn parkwindow.api.app:app --reload
Then open http://127.0.0.1:8000 for the commuter web app.

Commuters are identified only by an anonymous device token, sent in the
X-Device-Token header (NFR-05). The web app creates one on first use.

Endpoints (Section 7.4):
- I-1  POST   /v1/schedule-entries         add a class
- I-1  GET    /v1/schedule-entries         list this device's classes
- I-1  DELETE /v1/schedule-entries/{id}    remove one class
- I-2  GET    /v1/recommendations/{entry}  when to leave, and where to park
- I-4  DELETE /v1/me                       delete everything for this device
Planned: I-3 POST /v1/feedback (build step 7).
"""

from __future__ import annotations

import sqlite3
import uuid
from collections.abc import Iterator
from datetime import time
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException, Query, status
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from parkwindow import __version__, db
from parkwindow.config import Settings
from parkwindow.models import Facility, Permit, Recommendation, ScheduleEntry
from parkwindow.services.recommendation import (
    NoValidatedModel,
    OutsideForecastWindow,
    recommend,
)
from parkwindow.text import WEEKDAY_NAMES, clock, facility_name

STATIC = Path(__file__).resolve().parents[1] / "web" / "static"

app = FastAPI(
    title="ParkWindow",
    version=__version__,
    description="Forecasts commuter parking turnover and recommends a departure time.",
)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


# --- Dependencies -----------------------------------------------------------------


def get_conn() -> Iterator[sqlite3.Connection]:
    conn = db.connect(Settings.from_env().db_path)
    try:
        yield conn
    finally:
        conn.close()


def device_token(
    x_device_token: Annotated[str | None, Header()] = None,
) -> str:
    if not x_device_token or not 8 <= len(x_device_token) <= 64 or not all(
        c.isalnum() or c == "-" for c in x_device_token
    ):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Missing or invalid X-Device-Token header.")
    return x_device_token


Conn = Annotated[sqlite3.Connection, Depends(get_conn)]
Token = Annotated[str, Depends(device_token)]


# --- Schemas ------------------------------------------------------------------------


class EntryIn(BaseModel):
    weekday: int = Field(ge=0, le=4, description="0 = Monday ... 4 = Friday")
    start_time: time = Field(description="Class or shift start, e.g. 10:00")
    building: str = Field(min_length=1, max_length=60)
    preferred_facility: Facility
    drive_minutes: int = Field(ge=1, le=180)
    walk_minutes: int = Field(ge=0, le=60)


class EntryOut(EntryIn):
    id: str
    label: str


class RecommendationOut(BaseModel):
    id: str
    entry_id: str
    depart_by: str
    arrive_by: str
    facility: str
    backup_facility: str | None
    probability: float
    confidence: str
    explanation: str
    explanation_source: str
    model_version: str
    warnings: list[str]
    advisory: str = "Forecasts are advisory. Follow posted signs and permit rules."


def _entry_out(entry_id: str, entry: ScheduleEntry) -> EntryOut:
    return EntryOut(
        id=entry_id,
        weekday=entry.weekday,
        start_time=entry.start_time,
        building=entry.building,
        preferred_facility=entry.preferred_facility,
        drive_minutes=entry.drive_minutes,
        walk_minutes=entry.walk_minutes,
        label=f"{WEEKDAY_NAMES[entry.weekday]} {clock(entry.start_time)}, {entry.building}",
    )


def _recommendation_out(rec: Recommendation) -> RecommendationOut:
    return RecommendationOut(
        id=rec.id,
        entry_id=rec.entry_id,
        depart_by=clock(rec.depart_by),
        arrive_by=clock(rec.arrive_by),
        facility=facility_name(rec.facility.value),
        backup_facility=facility_name(rec.backup_facility.value) if rec.backup_facility else None,
        probability=rec.probability,
        confidence=rec.confidence.value,
        explanation=rec.explanation,
        explanation_source=rec.explanation_source.value,
        model_version=rec.model_version,
        warnings=list(rec.warnings),
    )


# --- Routes ---------------------------------------------------------------------------


@app.get("/", include_in_schema=False)
def web_app() -> FileResponse:
    return FileResponse(STATIC / "index.html")


@app.get("/health")
def health() -> dict[str, str]:
    """Liveness check."""
    return {"status": "ok", "version": __version__}


@app.post("/v1/schedule-entries", status_code=status.HTTP_201_CREATED)
def add_entry(body: EntryIn, conn: Conn, token: Token) -> EntryOut:
    entry_id = uuid.uuid4().hex[:12]
    entry = ScheduleEntry(device_token=token, **body.model_dump())
    db.save_entry(conn, entry_id, entry)
    return _entry_out(entry_id, entry)


@app.get("/v1/schedule-entries")
def my_entries(conn: Conn, token: Token) -> list[EntryOut]:
    return [_entry_out(entry_id, entry) for entry_id, entry in db.list_entries(conn, token)]


@app.delete("/v1/schedule-entries/{entry_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_entry(entry_id: str, conn: Conn, token: Token) -> None:
    if not db.delete_entry(conn, entry_id, token):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such class for this device.")


@app.get("/v1/recommendations/{entry_id}")
def get_recommendation(
    entry_id: str,
    conn: Conn,
    token: Token,
    permit: Annotated[Permit, Query()] = Permit.BLUE,
) -> RecommendationOut:
    entry = db.get_entry(conn, entry_id, token)
    if entry is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such class for this device.")
    try:
        rec = recommend(conn, entry, entry_id, permit=permit)
    except NoValidatedModel as err:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(err)) from None
    except OutsideForecastWindow as err:
        raise HTTPException(422, str(err)) from None  # unprocessable: outside the forecast
    return _recommendation_out(rec)


@app.delete("/v1/me", status_code=status.HTTP_204_NO_CONTENT)
def delete_my_data(conn: Conn, token: Token) -> None:
    deleted = db.delete_device_data(conn, token)
    db.audit(conn, "device_data_deleted", "commuter", f"{deleted} schedule entries removed")
