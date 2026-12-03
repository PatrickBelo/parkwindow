"""FAU class schedule to garage demand (FR-03)."""

from __future__ import annotations

import csv
from datetime import date, time
from pathlib import Path

from parkwindow.models import Facility
from parkwindow.pipeline.schedule import IN_PERSON_WEIGHT, campus_schedule

DATA = Path(__file__).resolve().parents[1] / "data" / "schedule"


def test_term_dates_come_from_the_schedule() -> None:
    schedule = campus_schedule()
    assert (schedule.term_start, schedule.term_end) == (date(2026, 8, 22), date(2026, 12, 16))
    assert schedule.in_session(date(2026, 12, 3))
    assert not schedule.in_session(date(2026, 12, 21))  # winter break
    assert not schedule.in_session(date(2026, 12, 5))   # Saturday


def test_buildings_map_to_the_garage_fau_names() -> None:
    garage_of = campus_schedule().garage_of
    assert garage_of["GS"] is Facility.GARAGE_1   # "Student parking is available in Parking Garage I."
    assert garage_of["SO"] is Facility.GARAGE_2   # "The best parking is in Parking Garage II."
    assert "EE" not in garage_of                  # Engineering East: Lots 1, 4, and 27


def test_fr03_seats_ending_matches_a_hand_count_from_the_csv() -> None:
    """Thursday 10:50, Garage 1: count it straight from the files, independently of the code."""
    with (DATA / "buildings.csv").open(encoding="utf-8") as handle:
        garage_1 = {r["building"] for r in csv.DictReader(handle) if r["garage"] == "garage_1"}
    with (DATA / "classes_202608.csv").open(encoding="utf-8") as handle:
        hand_count = sum(
            int(r["enrollment"]) * IN_PERSON_WEIGHT.get(r["instructional_method"], 0)
            for r in csv.DictReader(handle)
            if r["campus"] == "Boca Raton" and r["building"] in garage_1
            and "R" in r["days"] and r["end"] == "10:50"
        )
    assert hand_count > 1000
    assert campus_schedule().seats_ending(Facility.GARAGE_1, 3, time(10, 50)) == hand_count


def test_fr03_online_classes_and_lot_only_buildings_do_not_count() -> None:
    with (DATA / "buildings.csv").open(encoding="utf-8") as handle:
        garage_buildings = {r["building"] for r in csv.DictReader(handle) if r["garage"]}
    with (DATA / "classes_202608.csv").open(encoding="utf-8") as handle:
        rows = [r for r in csv.DictReader(handle) if r["campus"] == "Boca Raton"]

    counted = [r for r in rows if r["building"] in garage_buildings
               and IN_PERSON_WEIGHT.get(r["instructional_method"], 0)]
    online_near_garages = [r for r in rows if r["building"] in garage_buildings
                           and not IN_PERSON_WEIGHT.get(r["instructional_method"], 0)]
    lot_only = [r for r in rows if r["building"] and r["building"] not in garage_buildings]

    assert len(campus_schedule().meetings) == len(counted)
    assert online_near_garages and lot_only  # both exist in the data, and neither is counted


def test_largest_class_changes_are_the_real_fau_blocks() -> None:
    """Wednesdays and Thursdays let out at 10:50, 12:20, and 1:50 near Garage 1."""
    thursday = campus_schedule().class_changes(Facility.GARAGE_1, 3)
    top3 = sorted(sorted(thursday, key=lambda c: c.seats)[-3:], key=lambda c: c.at)
    assert [c.at for c in top3] == [time(10, 50), time(12, 20), time(13, 50)]
