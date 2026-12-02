"""C8 ingestion and C11 storage (build step 2)."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from parkwindow import db
from parkwindow.models import DataSource, Facility
from parkwindow.pipeline.ingestion import run_ingestion
from parkwindow.pipeline.sources import HandLoggedCsvSource, SyntheticSource


def test_fr02_every_stored_record_has_all_fields_and_bad_rows_are_logged(conn, tmp_path: Path) -> None:
    log = tmp_path / "hand_log.csv"
    log.write_text(
        "date,time,facility,available,total,notes\n"
        "2026-11-18,10:23,garage_2,398,1030,\n"
        "2026-11-18,10:36,garage_9,380,1030,typo\n",
        encoding="utf-8",
    )
    report = run_ingestion(conn, HandLoggedCsvSource(log), datetime.min, datetime.max)

    assert (report.stored, report.rejected) == (1, 1)
    [record] = db.load_occupancy(conn)
    assert record.source is DataSource.HAND_LOGGED
    assert record.dataset_version.startswith("hand-log-")
    [row] = conn.execute("SELECT line, reason FROM rejected_rows").fetchall()
    assert row["line"] == 3 and "unknown facility" in row["reason"]


def test_ingesting_the_same_data_twice_does_not_duplicate_it(conn) -> None:
    source = SyntheticSource(42)
    week = (datetime(2026, 11, 16), datetime(2026, 11, 21))
    run_ingestion(conn, source, *week)
    run_ingestion(conn, source, *week)
    assert len(db.load_occupancy(conn)) == len(source.fetch(*week))


def test_fr13_stuck_readings_are_flagged_for_that_source_only(loaded) -> None:
    stuck = loaded.execute(
        "SELECT facility, source, COUNT(*) AS n FROM occupancy WHERE stuck = 1 GROUP BY 1, 2"
    ).fetchall()
    assert [(r["facility"], r["source"], r["n"]) for r in stuck] == [("garage_1", "hand_logged", 4)]

    usable = db.load_occupancy(loaded)
    assert not any(
        r.facility is Facility.GARAGE_1 and r.source is DataSource.HAND_LOGGED for r in usable
    )
    assert len(db.load_occupancy(loaded, include_stuck=True)) == len(usable) + 4


def test_ingestion_writes_to_the_audit_log(loaded) -> None:
    events = [e.event for e in db.audit_events(loaded)]
    assert events.count("ingestion") == 2
    assert "stuck_counter" in events
