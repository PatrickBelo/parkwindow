"""C4 recommendation service (FR-06, FR-07, FR-09)."""

from __future__ import annotations

import re
from datetime import date, datetime, time

import pytest

from parkwindow import config, db
from parkwindow.models import (
    Confidence,
    Facility,
    Forecast,
    ModelStatus,
    ModelVersion,
    Permit,
    ScheduleEntry,
)
from parkwindow.pipeline.accuracy import approve_model, score_model
from parkwindow.pipeline.forecast import forecast_slots, run_forecast
from parkwindow.pipeline.ingestion import run_ingestion
from parkwindow.pipeline.schedule import campus_schedule
from parkwindow.text import clock
from parkwindow.pipeline.sources import SyntheticSource
from parkwindow.services.recommendation import (
    NoValidatedModel,
    OutsideForecastWindow,
    recommend,
)

TODAY = date(2026, 11, 25)


def entry(weekday=2, start=time(11, 0), preferred=Facility.GARAGE_1, drive=25, walk=8):
    return ScheduleEntry("device-token-1", weekday, start, "Engineering East", preferred, drive, walk)


def ask(conn, e, **kwargs):
    db.save_entry(conn, "e1", e)
    return recommend(conn, e, "e1", today=TODAY, **kwargs)


@pytest.fixture
def approved(conn):
    run_ingestion(conn, SyntheticSource(42), datetime(2026, 10, 26), datetime(2026, 11, 28))
    model = run_forecast(conn, date(2026, 11, 20))
    score_model(conn, model.id)
    approve_model(conn, model.id, "Patrick Belo")
    return conn


def install_model(conn, probability_for, model_id="m900", data_end=date(2026, 11, 20)):
    """A validated model whose probabilities are set by hand, for exact tests."""
    forecasts, samples = [], {}
    for facility in Facility:
        for weekday in range(5):
            for slot in forecast_slots():
                p = probability_for(facility, weekday, slot)
                forecasts.append(Forecast(facility, weekday, slot, p,
                                          Confidence.HIGH if p >= 0.8 else Confidence.LOW,
                                          False, model_id))
                samples[(facility, weekday, slot)] = 4
    model = ModelVersion(model_id, datetime(2026, 11, 21), date(2026, 10, 26), data_end,
                         accuracy=0.95, status=ModelStatus.VALIDATED, reviewer="test")
    db.save_model(conn, model, "test-data", forecasts, samples)


def test_nfr07_no_recommendation_without_an_approved_model(conn) -> None:
    run_ingestion(conn, SyntheticSource(42), datetime(2026, 10, 26), datetime(2026, 11, 21))
    run_forecast(conn, date(2026, 11, 20))  # draft only
    with pytest.raises(NoValidatedModel):
        ask(conn, entry())


def test_fr06_recommendation_matches_hand_calculation_within_5_minutes(conn) -> None:
    # Garage 1 is clear until 9:30 and again at 10:20 only.
    open_slots = {time(9, 0), time(9, 10), time(9, 20), time(10, 20)}
    install_model(conn, lambda f, d, s: 1.0 if f is Facility.GARAGE_2 or s in open_slots else 0.0)

    rec = ask(conn, entry(start=time(11, 0), drive=25, walk=8))
    # Latest arrival that still allows 10 min to park + 8 min walk before 11:00 is 10:42,
    # so the latest qualifying slot is 10:20 and departure is 10:20 - 25 min = 9:55.
    assert (rec.arrive_by, rec.depart_by) == (time(10, 20), time(9, 55))
    assert rec.facility is Facility.GARAGE_1
    assert rec.backup_facility is Facility.GARAGE_2


def test_fr06_switches_garage_when_preferred_never_reaches_target(conn) -> None:
    install_model(conn, lambda f, d, s: 0.9 if f is Facility.GARAGE_2 else 0.1)
    rec = ask(conn, entry())
    assert rec.facility is Facility.GARAGE_2
    assert any("Garage 1 is unlikely" in w for w in rec.warnings)


def test_fr06_falls_back_to_usual_buffer_when_nothing_qualifies(conn) -> None:
    install_model(conn, lambda f, d, s: 0.3)
    rec = ask(conn, entry(start=time(11, 0), drive=25, walk=8))
    # Usual 30-minute buffer: arrive 11:00 - 8 - 30 = 10:22, leave 9:57.
    assert (rec.arrive_by, rec.depart_by) == (time(10, 22), time(9, 57))
    assert rec.confidence is Confidence.LOW
    assert any("30-minute buffer" in w for w in rec.warnings)


def test_fr07_never_recommends_disallowed_facility(conn) -> None:
    # Garage 1 always looks perfect, but a green (resident) permit may not use it.
    install_model(conn, lambda f, d, s: 1.0 if f is Facility.GARAGE_1 else 0.85)
    rec = ask(conn, entry(preferred=Facility.GARAGE_1), permit=Permit.GREEN)
    assert rec.facility is Facility.GARAGE_2
    assert rec.backup_facility is None


@pytest.mark.parametrize("start", [time(6, 30), time(7, 5), time(16, 0)])
def test_class_outside_forecast_window_is_refused_not_guessed(conn, start) -> None:
    install_model(conn, lambda f, d, s: 1.0)
    with pytest.raises(OutsideForecastWindow):
        ask(conn, entry(start=start))


def test_fr09_stale_forecast_adds_a_warning(conn) -> None:
    install_model(conn, lambda f, d, s: 1.0, data_end=date(2026, 11, 1))
    rec = ask(conn, entry())
    assert any("24 days old" in w for w in rec.warnings)


def test_nfr04_recommendation_names_its_model_and_explanation_source(approved) -> None:
    rec = ask(approved, entry())
    assert rec.model_version == "m001"
    assert rec.explanation_source.value == "template"
    stored = approved.execute("SELECT entry_id FROM recommendations WHERE id = ?", (rec.id,)).fetchone()
    assert stored["entry_id"] == "e1"


def test_fr06_switches_when_another_garage_lets_you_leave_much_later(early_semester) -> None:
    """Early semester, Thursday 11:00: Garage 1 means arriving by 9:00; Garage 2 has room at 10:40."""
    rec = ask(early_semester, entry(weekday=3, start=time(11, 0)))
    assert rec.facility is Facility.GARAGE_2
    assert rec.backup_facility is Facility.GARAGE_1
    assert rec.arrive_by == time(10, 40)
    assert any("Garage 2 lets you leave 1 hour 40 minutes later" in w for w in rec.warnings)


def test_class_change_opening_is_named_in_the_explanation(early_semester) -> None:
    """Early semester, Wednesday 12:40: Garage 1 opens right after the 12:20 class change."""
    rec = ask(early_semester, entry(weekday=2, start=time(12, 40)))
    assert (rec.facility, rec.arrive_by) == (Facility.GARAGE_1, time(12, 20))
    assert "12:20 PM class change" in rec.explanation


def test_late_semester_garage_1_works_up_to_the_last_minute(approved) -> None:
    rec = ask(approved, entry(weekday=3, start=time(11, 0)))
    assert (rec.facility, rec.arrive_by, rec.depart_by) == (Facility.GARAGE_1, time(10, 40), time(10, 15))
    assert all("lets you leave" not in w for w in rec.warnings)  # no reason to switch


def test_fr08_explanations_contain_no_unsupported_claims(early_semester) -> None:
    """Every time and percentage in an explanation comes from the recommendation itself."""
    for weekday, start in [(0, time(11, 0)), (2, time(12, 40)), (3, time(11, 0)), (3, time(14, 30))]:
        e = entry(weekday=weekday, start=start)
        entry_id = f"e{weekday}-{start:%H%M}"
        db.save_entry(early_semester, entry_id, e)
        rec = recommend(early_semester, e, entry_id, today=TODAY)
        allowed_times = {clock(rec.arrive_by)}
        allowed_times |= {
            clock(c.at) for c in campus_schedule().class_changes(rec.facility, weekday)
        }
        for stated in re.findall(r"\d{1,2}:\d{2} [AP]M", rec.explanation):
            assert stated in allowed_times, (stated, rec.explanation)
        for percent in re.findall(r"(\d+)%", rec.explanation):
            assert int(percent) == round(rec.probability * 100), rec.explanation
        assert rec.explanation.count(". ") + 1 <= config.MAX_EXPLANATION_SENTENCES


def test_fr09_first_weeks_of_the_semester_add_a_warning_and_cap_confidence(conn) -> None:
    install_model(conn, lambda f, d, s: 1.0)
    db.save_entry(conn, "e1", entry())
    first_week = recommend(conn, entry(), "e1", today=date(2026, 8, 26))
    later = recommend(conn, entry(), "e1", today=date(2026, 11, 25))

    assert any("first weeks of the semester" in w for w in first_week.warnings)
    assert first_week.confidence is Confidence.MEDIUM
    assert later.confidence is Confidence.HIGH
