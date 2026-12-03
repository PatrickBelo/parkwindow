"""C9 forecast job (build step 3)."""

from __future__ import annotations

from datetime import date, time

import pytest

from parkwindow import config, db
from parkwindow.models import Confidence, DataSource, Facility, ModelStatus
from parkwindow.text import clock
from parkwindow.pipeline.forecast import (
    classify,
    dismissal_before,
    forecast_slots,
    run_forecast,
)

AS_OF = date(2026, 11, 20)  # Friday; 4 full weeks of synthetic history


def test_fr04_every_weekday_slot_has_probability_and_confidence(loaded) -> None:
    model = run_forecast(loaded, AS_OF)
    forecasts = db.load_forecasts(loaded, model.id)

    assert len(forecast_slots()) == 48
    assert len(forecasts) == len(Facility) * 5 * 48
    assert all(0.0 <= f.probability <= 1.0 for f in forecasts)
    assert all(isinstance(f.confidence, Confidence) for f in forecasts)


def test_forecasts_are_saved_as_draft_model_version(loaded) -> None:
    model = run_forecast(loaded, AS_OF)
    stored = db.get_model(loaded, model.id)
    assert stored.status is ModelStatus.DRAFT
    assert (stored.data_start, stored.data_end) == (date(2026, 10, 26), AS_OF)
    assert db.latest_validated_model(loaded) is None  # nothing reaches commuters yet


def test_nfr04_model_records_its_dataset_version(loaded) -> None:
    model = run_forecast(loaded, AS_OF)
    row = loaded.execute(
        "SELECT dataset_version FROM model_versions WHERE id = ?", (model.id,)
    ).fetchone()
    assert row["dataset_version"] == "synthetic-v2-schedule202608-seed42"


def test_fr05_each_turnover_flag_names_a_dismissal_in_prior_15_minutes(loaded) -> None:
    forecasts = db.load_forecasts(loaded, run_forecast(loaded, AS_OF).id)
    flagged = [f for f in forecasts if f.turnover_flag]

    assert flagged, "expected turnover windows after class changes"
    for f in flagged:
        dismissal = dismissal_before(f.facility, f.weekday, f.slot_start)
        assert dismissal is not None
        assert clock(dismissal) in f.dismissal_note
    assert all(f.dismissal_note is None for f in forecasts if not f.turnover_flag)


def test_early_semester_garage_1_opens_only_after_class_changes(early_semester) -> None:
    """Interview + schedule: full from mid-morning, with openings at FAU's real class changes."""
    model = db.latest_validated_model(early_semester)
    wednesday = {
        f.slot_start: f for f in db.load_forecasts(early_semester, model.id)
        if f.facility is Facility.GARAGE_1 and f.weekday == 2
    }
    assert wednesday[time(10, 30)].probability == 0.0
    for change in (time(10, 50), time(12, 20), time(13, 50)):
        assert wednesday[change].turnover_flag
        assert wednesday[change].probability > wednesday[time(10, 30)].probability


def test_late_semester_garage_1_has_room_all_day(loaded) -> None:
    """Hand log, 2026-12-03: Garage 1 never dropped below 95 open spaces."""
    forecasts = db.load_forecasts(loaded, run_forecast(loaded, AS_OF).id)
    garage_1 = [f for f in forecasts if f.facility is Facility.GARAGE_1]
    assert min(f.probability for f in garage_1) >= 0.75


def test_mondays_are_lighter_than_midweek(early_semester) -> None:
    """From the schedule: far fewer classes meet on Mondays near Garage 1."""
    model = db.latest_validated_model(early_semester)
    at_1030 = {
        f.weekday: f.probability for f in db.load_forecasts(early_semester, model.id)
        if f.facility is Facility.GARAGE_1 and f.slot_start == time(10, 30)
    }
    assert at_1030[0] > at_1030[2]


def test_fr13_forecast_excludes_stuck_counter_readings(loaded) -> None:
    """Garage 1's frozen 879 readings would look like plenty of space; they must never count."""
    hand_only = run_forecast(loaded, date(2026, 11, 18), sources=(DataSource.HAND_LOGGED,))
    forecasts = db.load_forecasts(loaded, hand_only.id)

    garage_1 = [f for f in forecasts if f.facility is Facility.GARAGE_1]
    garage_2 = [f for f in forecasts if f.facility is Facility.GARAGE_2 and f.probability > 0]
    assert all(f.probability == 0.0 for f in garage_1)
    assert garage_2  # Garage 2's real readings from the same morning still count


@pytest.mark.parametrize(
    "probability, samples, atypical, expected",
    [
        (0.9, 4, False, Confidence.HIGH),
        (0.8, 4, False, Confidence.HIGH),
        (0.6, 4, False, Confidence.MEDIUM),
        (0.4, 4, False, Confidence.LOW),
        (1.0, 3, False, Confidence.LOW),   # too little history
        (1.0, 4, True, Confidence.MEDIUM), # atypical period caps confidence
    ],
)
def test_confidence_rules(probability, samples, atypical, expected) -> None:
    assert classify(probability, samples, atypical) is expected


def test_forecast_with_no_data_is_an_error(conn) -> None:
    with pytest.raises(ValueError, match="No usable"):
        run_forecast(conn, AS_OF)


def test_model_ids_increase(loaded) -> None:
    first = run_forecast(loaded, AS_OF)
    second = run_forecast(loaded, AS_OF)
    assert (first.id, second.id) == ("m001", "m002")
    assert config.HISTORY_WEEKS == 4  # the 4-week rule the tests above rely on
