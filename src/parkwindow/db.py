"""C11 Database: SQLite storage for all records and the audit log.

Services and pipeline jobs go through the helpers here; nothing else writes
SQL. Times are stored as ISO-8601 text so the file stays readable in any
SQLite browser.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime, time
from pathlib import Path

from parkwindow.models import (
    AuditEvent,
    Confidence,
    DataSource,
    Facility,
    Forecast,
    ModelStatus,
    ModelVersion,
    OccupancyRecord,
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS occupancy (
    facility        TEXT NOT NULL,
    timestamp       TEXT NOT NULL,
    occupied        INTEGER NOT NULL,
    capacity        INTEGER NOT NULL,
    source          TEXT NOT NULL,
    dataset_version TEXT NOT NULL,
    stuck           INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (facility, timestamp, source)
);

CREATE TABLE IF NOT EXISTS rejected_rows (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    dataset_version TEXT NOT NULL,
    line            INTEGER NOT NULL,
    reason          TEXT NOT NULL,
    raw             TEXT NOT NULL,
    logged_at       TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS model_versions (
    id              TEXT PRIMARY KEY,
    created         TEXT NOT NULL,
    data_start      TEXT NOT NULL,
    data_end        TEXT NOT NULL,
    dataset_version TEXT NOT NULL,
    accuracy        REAL,
    status          TEXT NOT NULL,
    reviewer        TEXT,
    approved_at     TEXT
);

CREATE TABLE IF NOT EXISTS forecasts (
    model_version   TEXT NOT NULL REFERENCES model_versions(id),
    facility        TEXT NOT NULL,
    weekday         INTEGER NOT NULL,
    slot_start      TEXT NOT NULL,
    probability     REAL NOT NULL,
    confidence      TEXT NOT NULL,
    turnover_flag   INTEGER NOT NULL,
    dismissal_note  TEXT,
    samples         INTEGER NOT NULL,
    PRIMARY KEY (model_version, facility, weekday, slot_start)
);

CREATE TABLE IF NOT EXISTS schedule_entries (
    id                 TEXT PRIMARY KEY,
    device_token       TEXT NOT NULL,
    weekday            INTEGER NOT NULL,
    start_time         TEXT NOT NULL,
    building           TEXT NOT NULL,
    preferred_facility TEXT NOT NULL,
    drive_minutes      INTEGER NOT NULL,
    walk_minutes       INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS recommendations (
    id                 TEXT PRIMARY KEY,
    entry_id           TEXT NOT NULL REFERENCES schedule_entries(id),
    payload            TEXT NOT NULL,
    created            TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS feedback (
    recommendation_id  TEXT PRIMARY KEY REFERENCES recommendations(id),
    outcome            TEXT NOT NULL,
    submitted_at       TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_log (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    event    TEXT NOT NULL,
    actor    TEXT NOT NULL,
    time     TEXT NOT NULL,
    details  TEXT NOT NULL DEFAULT ''
);
"""


def connect(db_path: str | Path) -> sqlite3.Connection:
    """Open the database, creating its folder and tables if needed."""
    if str(db_path) != ":memory:":
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    init_schema(conn)
    return conn


def init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)


# --- Occupancy -------------------------------------------------------------------


def save_occupancy(conn: sqlite3.Connection, records: list[OccupancyRecord]) -> int:
    """Insert or replace records; returns how many were written."""
    conn.executemany(
        """INSERT OR REPLACE INTO occupancy
           (facility, timestamp, occupied, capacity, source, dataset_version, stuck)
           VALUES (?, ?, ?, ?, ?, ?, 0)""",
        [
            (r.facility.value, r.timestamp.isoformat(), r.occupied, r.capacity,
             r.source.value, r.dataset_version)
            for r in records
        ],
    )
    conn.commit()
    return len(records)


def mark_stuck(conn: sqlite3.Connection, facility: Facility, source: DataSource,
               start: datetime, end: datetime) -> int:
    """Flag one source's readings inside a stuck-counter run so forecasts skip them (FR-13)."""
    cursor = conn.execute(
        """UPDATE occupancy SET stuck = 1
           WHERE facility = ? AND source = ? AND timestamp BETWEEN ? AND ?""",
        (facility.value, source.value, start.isoformat(), end.isoformat()),
    )
    conn.commit()
    return cursor.rowcount


def load_occupancy(
    conn: sqlite3.Connection, *, include_stuck: bool = False
) -> list[OccupancyRecord]:
    sql = "SELECT * FROM occupancy"
    if not include_stuck:
        sql += " WHERE stuck = 0"
    rows = conn.execute(sql + " ORDER BY timestamp, facility").fetchall()
    return [
        OccupancyRecord(
            facility=Facility(row["facility"]),
            timestamp=datetime.fromisoformat(row["timestamp"]),
            occupied=row["occupied"],
            capacity=row["capacity"],
            source=DataSource(row["source"]),
            dataset_version=row["dataset_version"],
        )
        for row in rows
    ]


def save_rejection(conn: sqlite3.Connection, dataset_version: str, line: int,
                   reason: str, raw: dict[str, str]) -> None:
    conn.execute(
        "INSERT INTO rejected_rows (dataset_version, line, reason, raw, logged_at) VALUES (?, ?, ?, ?, ?)",
        (dataset_version, line, reason, json.dumps(raw), datetime.now().isoformat(timespec="seconds")),
    )
    conn.commit()


# --- Model versions and forecasts ---------------------------------------------------


def next_model_id(conn: sqlite3.Connection) -> str:
    count = conn.execute("SELECT COUNT(*) FROM model_versions").fetchone()[0]
    return f"m{count + 1:03d}"


def save_model(conn: sqlite3.Connection, model: ModelVersion, dataset_version: str,
               forecasts: list[Forecast], samples: dict[tuple, int]) -> None:
    conn.execute(
        """INSERT INTO model_versions
           (id, created, data_start, data_end, dataset_version, accuracy, status, reviewer, approved_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (model.id, model.created.isoformat(timespec="seconds"), model.data_start.isoformat(),
         model.data_end.isoformat(), dataset_version, model.accuracy, model.status.value,
         model.reviewer, model.approved_at.isoformat() if model.approved_at else None),
    )
    conn.executemany(
        """INSERT INTO forecasts
           (model_version, facility, weekday, slot_start, probability, confidence,
            turnover_flag, dismissal_note, samples)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        [
            (f.model_version, f.facility.value, f.weekday, f.slot_start.isoformat(),
             f.probability, f.confidence.value, int(f.turnover_flag), f.dismissal_note,
             samples[(f.facility, f.weekday, f.slot_start)])
            for f in forecasts
        ],
    )
    conn.commit()


def _model_from_row(row: sqlite3.Row) -> ModelVersion:
    return ModelVersion(
        id=row["id"],
        created=datetime.fromisoformat(row["created"]),
        data_start=date.fromisoformat(row["data_start"]),
        data_end=date.fromisoformat(row["data_end"]),
        accuracy=row["accuracy"],
        status=ModelStatus(row["status"]),
        reviewer=row["reviewer"],
        approved_at=datetime.fromisoformat(row["approved_at"]) if row["approved_at"] else None,
    )


def get_model(conn: sqlite3.Connection, model_id: str) -> ModelVersion | None:
    row = conn.execute("SELECT * FROM model_versions WHERE id = ?", (model_id,)).fetchone()
    return _model_from_row(row) if row else None


def list_models(conn: sqlite3.Connection) -> list[ModelVersion]:
    rows = conn.execute("SELECT * FROM model_versions ORDER BY id").fetchall()
    return [_model_from_row(row) for row in rows]


def latest_validated_model(conn: sqlite3.Connection) -> ModelVersion | None:
    """The model commuters are served: the newest Validated version (NFR-07)."""
    row = conn.execute(
        "SELECT * FROM model_versions WHERE status = ? ORDER BY id DESC LIMIT 1",
        (ModelStatus.VALIDATED.value,),
    ).fetchone()
    return _model_from_row(row) if row else None


def load_forecasts(conn: sqlite3.Connection, model_id: str) -> list[Forecast]:
    rows = conn.execute(
        "SELECT * FROM forecasts WHERE model_version = ? ORDER BY facility, weekday, slot_start",
        (model_id,),
    ).fetchall()
    return [
        Forecast(
            facility=Facility(row["facility"]),
            weekday=row["weekday"],
            slot_start=time.fromisoformat(row["slot_start"]),
            probability=row["probability"],
            confidence=Confidence(row["confidence"]),
            turnover_flag=bool(row["turnover_flag"]),
            model_version=row["model_version"],
            dismissal_note=row["dismissal_note"],
        )
        for row in rows
    ]


# --- Audit log ------------------------------------------------------------------------


def audit(conn: sqlite3.Connection, event: str, actor: str, details: str = "") -> None:
    conn.execute(
        "INSERT INTO audit_log (event, actor, time, details) VALUES (?, ?, ?, ?)",
        (event, actor, datetime.now().isoformat(timespec="seconds"), details),
    )
    conn.commit()


def audit_events(conn: sqlite3.Connection) -> list[AuditEvent]:
    rows = conn.execute("SELECT * FROM audit_log ORDER BY id").fetchall()
    return [
        AuditEvent(row["event"], row["actor"], datetime.fromisoformat(row["time"]), row["details"])
        for row in rows
    ]
