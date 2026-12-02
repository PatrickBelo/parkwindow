"""C10 scoring and the approval gate (NFR-02, NFR-07)."""

from __future__ import annotations

from datetime import date, datetime

import pytest

from parkwindow import db
from parkwindow.models import Facility, ModelStatus
from parkwindow.pipeline.accuracy import (
    ApprovalRefused,
    approve_model,
    restrict_model,
    score_model,
)
from parkwindow.pipeline.forecast import run_forecast
from parkwindow.pipeline.ingestion import run_ingestion
from parkwindow.pipeline.sources import SyntheticSource


@pytest.fixture
def with_held_out(conn):
    """Four training weeks ending Fri 2026-11-20, then a held-out week."""
    run_ingestion(conn, SyntheticSource(42), datetime(2026, 10, 26), datetime(2026, 11, 28))
    model = run_forecast(conn, date(2026, 11, 20))
    return conn, model.id


def test_nfr02_model_is_scored_on_days_it_never_saw(with_held_out) -> None:
    conn, model_id = with_held_out
    report = score_model(conn, model_id)
    assert (report.held_out_start, report.held_out_end) == (date(2026, 11, 21), date(2026, 11, 27))
    assert report.checked == 2 * 5 * 48  # 2 garages x 5 weekdays x 48 slots
    assert report.accuracy >= 0.8
    assert db.get_model(conn, model_id).accuracy == pytest.approx(report.accuracy)


def test_nfr02_scores_are_reported_per_garage(with_held_out) -> None:
    conn, model_id = with_held_out
    report = score_model(conn, model_id)
    assert set(report.by_facility) == {Facility.GARAGE_1, Facility.GARAGE_2}


def test_scoring_needs_held_out_data(conn) -> None:
    run_ingestion(conn, SyntheticSource(42), datetime(2026, 10, 26), datetime(2026, 11, 21))
    model = run_forecast(conn, date(2026, 11, 20))
    with pytest.raises(ValueError, match="No held-out readings"):
        score_model(conn, model.id)


def test_nfr07_approval_requires_a_score(with_held_out) -> None:
    conn, model_id = with_held_out
    with pytest.raises(ApprovalRefused, match="not been scored"):
        approve_model(conn, model_id, "Patrick Belo")


def test_fr12_model_below_80_percent_cannot_be_approved(with_held_out) -> None:
    conn, model_id = with_held_out
    db.set_model_accuracy(conn, model_id, 0.62)
    with pytest.raises(ApprovalRefused, match="below the 80%"):
        approve_model(conn, model_id, "Patrick Belo")
    assert db.get_model(conn, model_id).status is ModelStatus.DRAFT
    assert "approval_refused" in [e.event for e in db.audit_events(conn)]


def test_nfr07_approved_model_is_served_and_logged(with_held_out) -> None:
    conn, model_id = with_held_out
    score_model(conn, model_id)
    approve_model(conn, model_id, "Patrick Belo")

    served = db.latest_validated_model(conn)
    assert (served.id, served.reviewer) == (model_id, "Patrick Belo")
    assert served.approved_at is not None
    assert "model_approved" in [e.event for e in db.audit_events(conn)]


def test_restricting_the_newest_model_falls_back_to_the_previous_one(with_held_out) -> None:
    conn, first = with_held_out
    score_model(conn, first)
    approve_model(conn, first, "Patrick Belo")
    second = run_forecast(conn, date(2026, 11, 20)).id
    score_model(conn, second)
    approve_model(conn, second, "Patrick Belo")
    assert db.latest_validated_model(conn).id == second

    restrict_model(conn, second, "Patrick Belo", "accuracy dropped")
    assert db.latest_validated_model(conn).id == first
