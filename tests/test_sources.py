"""Occupancy sources: hand-logged CSV and synthetic generator (build step 1)."""

from __future__ import annotations

from datetime import date, datetime, time
from pathlib import Path

import pytest

from parkwindow import config
from parkwindow.models import DataSource, Facility
from parkwindow.pipeline.quality import find_stuck_counters
from parkwindow.pipeline.schedule import campus_schedule
from parkwindow.pipeline.sources import (
    HandLoggedCsvSource,
    SyntheticSource,
    class_change_opening,
    semester_peak,
    weekday_load,
)

REPO = Path(__file__).resolve().parents[1]
REAL_HAND_LOG = REPO / "data" / "hand_logged" / "hand_log.csv"
ALL_TIME = (datetime.min, datetime.max)

HEADER = "date,time,facility,available,total,notes\n"


def days_covering(records) -> tuple[datetime, datetime]:
    """From the start of the first day to the end of the last day in records."""
    days = sorted({r.timestamp.date() for r in records})
    return datetime.combine(days[0], time.min), datetime.combine(days[-1], time.max)


def write_log(tmp_path: Path, rows: str) -> HandLoggedCsvSource:
    path = tmp_path / "hand_log.csv"
    path.write_text(HEADER + rows, encoding="utf-8")
    return HandLoggedCsvSource(path)


# --- Hand-logged CSV -------------------------------------------------------------


def test_hand_log_reads_template_columns(tmp_path: Path) -> None:
    source = write_log(tmp_path, "2026-11-18,10:23,garage_2,398,1030,\n")
    [record] = source.fetch(*ALL_TIME)
    assert record.facility is Facility.GARAGE_2
    assert record.timestamp == datetime(2026, 11, 18, 10, 23)
    assert record.available == 398
    assert record.capacity == 1030
    assert record.source is DataSource.HAND_LOGGED
    assert record.dataset_version.startswith("hand-log-")


def test_hand_log_blank_total_uses_configured_capacity(tmp_path: Path) -> None:
    source = write_log(tmp_path, "2026-11-18,10:23,garage_1,879,,\n")
    [record] = source.fetch(*ALL_TIME)
    assert record.capacity == config.FACILITY_PROFILES["garage_1"].capacity


@pytest.mark.parametrize(
    "row, reason",
    [
        ("11/18/2026,10:23,garage_2,398,,", "bad date"),
        ("2026-11-18,10.23am,garage_2,398,,", "bad time"),
        ("2026-11-18,10:23,garage_3,398,,", "unknown facility"),
        ("2026-11-18,10:23,garage_2,lots,,", "not a whole number"),
        ("2026-11-18,10:23,garage_2,1200,1030,", "outside"),
        ("2026-11-18,10:23,garage_2,-1,1030,", "outside"),
    ],
)
def test_fr02_malformed_rows_are_rejected_with_a_reason(
    tmp_path: Path, row: str, reason: str
) -> None:
    good = "2026-11-18,10:36,garage_2,380,,\n"
    source = write_log(tmp_path, row + "\n" + good)
    records = source.fetch(*ALL_TIME)
    assert [r.available for r in records] == [380]  # the good row still loads
    [rejection] = source.rejected
    assert rejection.line == 2
    assert reason in rejection.reason


def test_hand_log_missing_column_is_an_error(tmp_path: Path) -> None:
    path = tmp_path / "hand_log.csv"
    path.write_text("date,time,available\n2026-11-18,10:23,398\n", encoding="utf-8")
    with pytest.raises(ValueError, match="facility"):
        HandLoggedCsvSource(path).fetch(*ALL_TIME)


def test_hand_log_fetch_respects_time_range(tmp_path: Path) -> None:
    source = write_log(
        tmp_path,
        "2026-11-18,10:23,garage_2,398,,\n2026-11-18,11:04,garage_2,370,,\n",
    )
    records = source.fetch(datetime(2026, 11, 18, 10, 30), datetime(2026, 11, 18, 12))
    assert [r.available for r in records] == [370]


def test_nfr04_hand_log_version_changes_when_file_changes(tmp_path: Path) -> None:
    source = write_log(tmp_path, "2026-11-18,10:23,garage_2,398,,\n")
    before = source.dataset_version
    with source.csv_path.open("a", encoding="utf-8") as handle:
        handle.write("2026-11-18,10:36,garage_2,380,,\n")
    assert source.dataset_version != before


def test_committed_hand_log_has_no_rejected_rows() -> None:
    source = HandLoggedCsvSource(REAL_HAND_LOG)
    assert source.fetch(*ALL_TIME)
    assert source.rejected == []


# --- Synthetic generator ---------------------------------------------------------

WEEK = (datetime(2026, 11, 16), datetime(2026, 11, 23))  # Mon 16 - Sun 22, in the term
G1 = config.FACILITY_PROFILES["garage_1"]


def test_synthetic_source_is_repeatable_for_the_same_seed() -> None:
    assert SyntheticSource(42).fetch(*WEEK) == SyntheticSource(42).fetch(*WEEK)


def test_synthetic_source_differs_for_another_seed() -> None:
    assert SyntheticSource(42).fetch(*WEEK) != SyntheticSource(7).fetch(*WEEK)


def test_synthetic_source_covers_weekdays_every_10_minutes() -> None:
    records = SyntheticSource(42).fetch(*WEEK)
    readings_per_day = (15 - 7) * 60 // config.SYNTHETIC_INTERVAL_MINUTES + 1  # 7:00-15:00
    assert len(records) == 5 * len(Facility) * readings_per_day
    assert {r.timestamp.weekday() for r in records} == {0, 1, 2, 3, 4}
    assert all(config.DAY_START <= r.timestamp.time() <= config.DAY_END for r in records)


def test_nfr12_synthetic_records_are_labeled_synthetic() -> None:
    records = SyntheticSource(42).fetch(*WEEK)
    assert {r.source for r in records} == {DataSource.SYNTHETIC}
    assert {r.dataset_version for r in records} == {"synthetic-v2-schedule202608-seed42"}


def test_class_change_frees_spaces_only_shortly_after_it() -> None:
    schedule = campus_schedule()
    thursday = date(2026, 12, 3)  # 10:50 is the largest Thursday class change near Garage 1
    opening = lambda at: class_change_opening(G1, schedule, Facility.GARAGE_1, thursday, at, 1.0)
    assert opening(time(10, 40)) == 0
    assert opening(time(10, 50)) > 0.05
    assert opening(time(11, 20)) == 0


def test_garages_are_fuller_early_in_the_semester() -> None:
    """Attendance falls over the term (interview, and the 12/03 hand log)."""
    schedule = campus_schedule()
    assert semester_peak(G1, schedule, date(2026, 9, 3)) == G1.early_peak
    assert semester_peak(G1, schedule, date(2026, 12, 3)) == pytest.approx(G1.late_peak)
    assert semester_peak(G1, schedule, date(2026, 10, 15)) < G1.early_peak


def test_busier_weekdays_have_more_class_demand() -> None:
    """From the schedule: Tuesday is Garage 1's busiest day and Monday its lightest."""
    loads = [weekday_load(campus_schedule(), Facility.GARAGE_1, d) for d in range(5)]
    assert loads.index(max(loads)) == 1
    assert loads.index(min(loads)) == 0


def test_days_outside_the_semester_stay_at_base_level() -> None:
    winter_break = SyntheticSource(42, (Facility.GARAGE_1,)).fetch(
        datetime(2026, 12, 21), datetime(2026, 12, 22)
    )
    assert winter_break
    assert all(r.occupied / r.capacity < G1.base_fill + 0.05 for r in winter_break)


def trustworthy_readings(facility: Facility):
    """Hand-logged readings for a garage, minus any from a stuck counter (FR-13)."""
    logged = HandLoggedCsvSource(REAL_HAND_LOG).fetch(*ALL_TIME)
    stuck = find_stuck_counters(logged)
    return [
        r for r in logged
        if r.facility is facility
        and not any(s.facility is r.facility and s.start <= r.timestamp <= s.end for s in stuck)
    ]


@pytest.mark.parametrize("facility", list(Facility))
def test_synthetic_data_is_calibrated_to_hand_logged_readings(facility: Facility) -> None:
    """Every trustworthy real reading is within 5% of capacity of what the synthetic counter
    showed at that moment (its latest reading at or before that time), and within 2.5% on
    average. Frozen counters are left out: they can't calibrate anything.
    """
    real = trustworthy_readings(facility)
    assert real, f"no trustworthy {facility.value} readings in the hand log"
    synthetic = SyntheticSource(42, (facility,)).fetch(*days_covering(real))
    capacity = config.FACILITY_PROFILES[facility.value].capacity

    gaps = []
    for reading in real:
        shown = max((s for s in synthetic if s.timestamp <= reading.timestamp),
                    key=lambda s: s.timestamp)
        gaps.append(abs(shown.available - reading.available))
        assert gaps[-1] <= 0.05 * capacity, reading.timestamp
    assert sum(gaps) / len(gaps) <= 0.025 * capacity
