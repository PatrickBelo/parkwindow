"""FAU's class schedule, turned into parking demand by garage (I-6, FR-03).

Two public FAU sources, both committed under data/schedule/:
- classes_<term>.csv: every class meeting, from FAU's public class search
  (downloaded once with scripts/fetch_schedule.py).
- buildings.csv: each campus building's code and the garage FAU's campus map
  tells students to park in for it. Buildings FAU sends to surface lots have
  no garage and do not count toward either garage.

Only in-person Boca Raton classes count; partly online classes count half,
fully online classes not at all.
"""

from __future__ import annotations

import csv
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, time
from functools import lru_cache
from pathlib import Path

from parkwindow.models import Facility

DATA = Path(__file__).resolve().parents[3] / "data" / "schedule"
DEFAULT_CLASSES = DATA / "classes_202608.csv"
DEFAULT_BUILDINGS = DATA / "buildings.csv"
CAMPUS = "Boca Raton"

# Share of enrolled students who are physically on campus for a meeting.
IN_PERSON_WEIGHT = {
    "In-Person": 1.0,
    "Primarily Classroom": 1.0,
    "In-Person w/Live Remote Option": 1.0,
    "In-Person w/Recorded Lecture": 1.0,
    "Multi Campus: Main Location": 1.0,
    "Mixed Online and Classroom": 0.5,
}
DAY_LETTER = ("M", "T", "W", "R", "F", "S", "U")  # FAU's codes; R = Thursday


@dataclass(frozen=True)
class Meeting:
    facility: Facility
    days: str
    begin: time
    end: time
    seats: float  # enrollment x in-person weight
    start_date: date
    end_date: date


@dataclass(frozen=True)
class ClassChange:
    """Classes near a garage ending at the same time, and the seats they free."""

    at: time
    seats: float


class CampusSchedule:
    def __init__(self, classes_csv: Path = DEFAULT_CLASSES,
                 buildings_csv: Path = DEFAULT_BUILDINGS) -> None:
        with Path(buildings_csv).open(encoding="utf-8", newline="") as handle:
            self.garage_of = {
                row["building"]: Facility(row["garage"])
                for row in csv.DictReader(handle) if row["garage"]
            }

        self.meetings: list[Meeting] = []
        self._changes: dict[tuple, list[ClassChange]] = {}
        starts: Counter[date] = Counter()
        ends: Counter[date] = Counter()
        with Path(classes_csv).open(encoding="utf-8", newline="") as handle:
            for row in csv.DictReader(handle):
                weight = IN_PERSON_WEIGHT.get(row["instructional_method"], 0.0)
                facility = self.garage_of.get(row["building"])
                if row["campus"] != CAMPUS or not weight or facility is None:
                    continue
                meeting = Meeting(
                    facility=facility,
                    days=row["days"],
                    begin=time.fromisoformat(row["begin"]),
                    end=time.fromisoformat(row["end"]),
                    seats=int(row["enrollment"]) * weight,
                    start_date=datetime.strptime(row["start_date"], "%m/%d/%Y").date(),
                    end_date=datetime.strptime(row["end_date"], "%m/%d/%Y").date(),
                )
                self.meetings.append(meeting)
                starts[meeting.start_date] += 1
                ends[meeting.end_date] += 1

        # The dates most classes share are the term's first and last day.
        self.term_start = starts.most_common(1)[0][0]
        self.term_end = ends.most_common(1)[0][0]

    def in_session(self, day: date) -> bool:
        return day.weekday() < 5 and self.term_start <= day <= self.term_end

    def _meets(self, meeting: Meeting, weekday: int, day: date | None) -> bool:
        if DAY_LETTER[weekday] not in meeting.days:
            return False
        return day is None or meeting.start_date <= day <= meeting.end_date

    def class_changes(self, facility: Facility, weekday: int,
                      day: date | None = None) -> list[ClassChange]:
        """Seats freed near a garage at each class end time, earliest first."""
        key = (facility, weekday, day)
        if key not in self._changes:  # computed once per garage and day, then reused
            freed: Counter[time] = Counter()
            for meeting in self.meetings:
                if meeting.facility is facility and self._meets(meeting, weekday, day):
                    freed[meeting.end] += meeting.seats
            self._changes[key] = [ClassChange(at, seats) for at, seats in sorted(freed.items())]
        return self._changes[key]

    def seats_ending(self, facility: Facility, weekday: int, slot: time,
                     slot_minutes: int = 10) -> float:
        """FR-03: seats in classes near a garage that end within this slot."""
        start = slot.hour * 60 + slot.minute
        return sum(
            change.seats for change in self.class_changes(facility, weekday)
            if start <= change.at.hour * 60 + change.at.minute < start + slot_minutes
        )

    def largest_change(self, facility: Facility) -> float:
        """The most seats freed near this garage by any single class change in a week."""
        return max(
            (c.seats for weekday in range(5) for c in self.class_changes(facility, weekday)),
            default=0.0,
        )


@lru_cache(maxsize=1)
def campus_schedule() -> CampusSchedule:
    """The committed Fall 2026 schedule, loaded once."""
    return CampusSchedule()
