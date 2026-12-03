"""C10 Accuracy monitor and the model approval gate (NFR-02, NFR-07, FR-12).

Scoring (NFR-02): a model is tested on readings it never saw, the days right
after its training data ends. For each facility, weekday slot, and held-out
day with a reading, the forecast "predicts space" when its probability is at
least 0.5. It scores a hit when that matches what happened: at least
FREE_SPACE_MARGIN spaces free within PARK_SEARCH_MINUTES of the slot start.

Approval (NFR-07): a reviewer may approve a scored model only if its
accuracy is at least APPROVAL_THRESHOLD. Only Validated models are ever
shown to commuters, and every decision goes to the audit log.

Scope note: the reviewer workbench (C2) is a command-line step for the
prototype instead of a web page:

    python -m parkwindow.pipeline.run score   --model m001
    python -m parkwindow.pipeline.run approve --model m001 --reviewer "Patrick Belo"
"""

from __future__ import annotations

import sqlite3
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from parkwindow import config, db
from parkwindow.models import Facility, ModelStatus


class ApprovalRefused(Exception):
    """A model failed the approval gate."""


@dataclass
class AccuracyReport:
    model_id: str
    held_out_start: object
    held_out_end: object
    checked: int = 0
    hits: int = 0
    by_facility: dict[Facility, tuple[int, int]] = field(default_factory=dict)

    @property
    def accuracy(self) -> float:
        return self.hits / self.checked if self.checked else 0.0


def score_model(conn: sqlite3.Connection, model_id: str,
                held_out_days: int = 7) -> AccuracyReport:
    model = db.get_model(conn, model_id)
    if model is None:
        raise ValueError(f"No model {model_id}")

    versions = db.model_dataset_versions(conn, model_id)
    start = model.data_end + timedelta(days=1)
    end = model.data_end + timedelta(days=held_out_days)
    held_out = [
        r for r in db.load_occupancy(conn)  # stuck readings excluded
        if r.dataset_version in versions and start <= r.timestamp.date() <= end
    ]
    if not held_out:
        raise ValueError(
            f"No held-out readings between {start} and {end}; ingest data past {model.data_end}"
        )

    forecasts = {
        (f.facility, f.weekday, f.slot_start): f for f in db.load_forecasts(conn, model_id)
    }
    by_day = defaultdict(list)
    for record in held_out:
        by_day[(record.facility, record.timestamp.date())].append(record)

    report = AccuracyReport(model_id, start, end)
    tallies: dict[Facility, list[int]] = defaultdict(lambda: [0, 0])
    for (facility, day), readings in by_day.items():
        for (f_facility, weekday, slot), forecast in forecasts.items():
            if f_facility is not facility or weekday != day.weekday():
                continue
            window_start = datetime.combine(day, slot)
            window_end = window_start + timedelta(minutes=config.PARK_SEARCH_MINUTES)
            window = [r for r in readings if window_start <= r.timestamp < window_end]
            if not window:
                continue
            observed = max(r.available for r in window) >= config.FREE_SPACE_MARGIN
            predicted = forecast.probability >= 0.5
            tallies[facility][0] += predicted == observed
            tallies[facility][1] += 1

    report.by_facility = {f: (h, n) for f, (h, n) in tallies.items()}
    report.hits = sum(h for h, _ in report.by_facility.values())
    report.checked = sum(n for _, n in report.by_facility.values())

    db.set_model_accuracy(conn, model_id, report.accuracy)
    db.audit(conn, "model_scored", "accuracy",
             f"{model_id}: {report.hits}/{report.checked} = {report.accuracy:.1%} "
             f"on {start} to {end}")
    return report


def approve_model(conn: sqlite3.Connection, model_id: str, reviewer: str) -> None:
    model = db.get_model(conn, model_id)
    if model is None:
        raise ApprovalRefused(f"No model {model_id}")
    if model.status is ModelStatus.VALIDATED:
        raise ApprovalRefused(f"{model_id} is already validated")
    if model.accuracy is None:
        raise ApprovalRefused(f"{model_id} has not been scored yet; run score first")
    if model.accuracy < config.APPROVAL_THRESHOLD:
        db.audit(conn, "approval_refused", reviewer,
                 f"{model_id}: accuracy {model.accuracy:.1%} below {config.APPROVAL_THRESHOLD:.0%}")
        raise ApprovalRefused(
            f"{model_id} accuracy {model.accuracy:.1%} is below the "
            f"{config.APPROVAL_THRESHOLD:.0%} approval threshold"
        )
    db.set_model_status(conn, model_id, ModelStatus.VALIDATED, reviewer, datetime.now())
    db.audit(conn, "model_approved", reviewer, f"{model_id} at {model.accuracy:.1%}")


def restrict_model(conn: sqlite3.Connection, model_id: str, reviewer: str, reason: str) -> None:
    """Take a model out of service; the previous Validated model is served instead."""
    if db.get_model(conn, model_id) is None:
        raise ValueError(f"No model {model_id}")
    db.set_model_status(conn, model_id, ModelStatus.RESTRICTED, reviewer, None)
    db.audit(conn, "model_restricted", reviewer, f"{model_id}: {reason}")
