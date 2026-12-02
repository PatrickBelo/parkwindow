"""C8 Ingestion job.

Loads occupancy through an OccupancySource (I-5), keeps a record of every
rejected row (FR-02), and flags stuck-counter runs so the forecast job skips
them (FR-13).

Scope note: loading the Registrar's class schedule (I-6, FR-03) is deferred
while guest access is unconfirmed (Q-3). Class change times come from the
placeholder list in config.DISMISSAL_TIMES instead.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from datetime import datetime

from parkwindow import db
from parkwindow.pipeline.quality import StuckRun, find_stuck_counters
from parkwindow.pipeline.sources import HandLoggedCsvSource, OccupancySource


@dataclass
class IngestReport:
    stored: int = 0
    rejected: int = 0
    stuck_runs: list[StuckRun] = field(default_factory=list)
    stuck_readings: int = 0


def run_ingestion(
    conn: sqlite3.Connection, source: OccupancySource, start: datetime, end: datetime
) -> IngestReport:
    records = source.fetch(start, end)
    report = IngestReport(stored=db.save_occupancy(conn, records))

    if isinstance(source, HandLoggedCsvSource):
        for rejection in source.rejected:
            db.save_rejection(conn, source.dataset_version, rejection.line,
                              rejection.reason, rejection.raw)
        report.rejected = len(source.rejected)

    report.stuck_runs = find_stuck_counters(records)
    for run in report.stuck_runs:
        report.stuck_readings += db.mark_stuck(conn, run.facility, run.source, run.start, run.end)
        db.audit(conn, "stuck_counter", "ingestion",
                 f"{run.facility.value} at {run.available} available, "
                 f"{run.start:%Y-%m-%d %H:%M}-{run.end:%H:%M}")

    db.audit(conn, "ingestion", "ingestion",
             f"stored {report.stored}, rejected {report.rejected}, "
             f"stuck readings {report.stuck_readings}")
    return report
