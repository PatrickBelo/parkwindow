"""Occupancy adapter (interface I-5).

Everything downstream reads occupancy through OccupancySource, so real
Parking Services data could replace synthetic data by adding one class here,
with no other changes (CH-3).
"""

from __future__ import annotations

import csv
import hashlib
import logging
import random
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path

from parkwindow import config
from parkwindow.models import DataSource, Facility, OccupancyRecord
from parkwindow.pipeline.schedule import CampusSchedule, campus_schedule

log = logging.getLogger(__name__)


class OccupancySource(ABC):
    """Provides occupancy records for a time range."""

    @abstractmethod
    def fetch(self, start: datetime, end: datetime) -> list[OccupancyRecord]:
        """Return records with start <= timestamp < end, oldest first."""


# --- Hand-logged counts ------------------------------------------------------------

HAND_LOG_COLUMNS = ("date", "time", "facility", "available", "total", "notes")


@dataclass(frozen=True)
class Rejection:
    """A row that could not be used, and why (FR-02)."""

    line: int
    reason: str
    raw: dict[str, str]


class HandLoggedCsvSource(OccupancySource):
    """Counts recorded by hand from the FAU Parking app (data/hand_logged/).

    Malformed rows are skipped and kept in ``rejected`` with a reason, so one
    typo never stops the pipeline. A blank ``total`` falls back to the
    facility's configured capacity.
    """

    def __init__(self, csv_path: str | Path) -> None:
        self.csv_path = Path(csv_path)
        self.rejected: list[Rejection] = []

    @property
    def dataset_version(self) -> str:
        """Changes whenever the file's contents change (NFR-04)."""
        digest = hashlib.sha256(self.csv_path.read_bytes()).hexdigest()
        return f"hand-log-{digest[:10]}"

    def fetch(self, start: datetime, end: datetime) -> list[OccupancyRecord]:
        self.rejected = []
        version = self.dataset_version
        records: list[OccupancyRecord] = []

        with self.csv_path.open(newline="", encoding="utf-8") as handle:
            reader = csv.DictReader(handle)
            missing = set(HAND_LOG_COLUMNS[:4]) - set(reader.fieldnames or ())
            if missing:
                raise ValueError(f"{self.csv_path} is missing columns: {sorted(missing)}")

            # Line 1 is the header, so data starts on line 2.
            for line, row in enumerate(reader, start=2):
                try:
                    record = self._parse(row, version)
                except ValueError as err:
                    self.rejected.append(Rejection(line, str(err), dict(row)))
                    log.warning("Rejected %s line %d: %s", self.csv_path.name, line, err)
                    continue
                if start <= record.timestamp < end:
                    records.append(record)

        return sorted(records, key=lambda r: (r.timestamp, r.facility.value))

    @staticmethod
    def _parse(row: dict[str, str], version: str) -> OccupancyRecord:
        clean = {k: (v or "").strip() for k, v in row.items() if k}

        try:
            day = datetime.strptime(clean["date"], "%Y-%m-%d").date()
        except ValueError:
            raise ValueError(f"bad date {clean['date']!r}, expected YYYY-MM-DD") from None
        try:
            clock = datetime.strptime(clean["time"], "%H:%M").time()
        except ValueError:
            raise ValueError(f"bad time {clean['time']!r}, expected HH:MM") from None
        try:
            facility = Facility(clean["facility"].lower())
        except ValueError:
            raise ValueError(f"unknown facility {clean['facility']!r}") from None
        try:
            available = int(clean["available"])
        except ValueError:
            raise ValueError(f"available {clean['available']!r} is not a whole number") from None

        if clean.get("total"):
            try:
                total = int(clean["total"])
            except ValueError:
                raise ValueError(f"total {clean['total']!r} is not a whole number") from None
        else:
            total = config.FACILITY_PROFILES[facility.value].capacity

        if not 0 <= available <= total:
            raise ValueError(f"available {available} is outside 0-{total}")

        return OccupancyRecord(
            facility=facility,
            timestamp=datetime.combine(day, clock),
            occupied=total - available,
            capacity=total,
            source=DataSource.HAND_LOGGED,
            dataset_version=version,
        )


# --- Synthetic counts ----------------------------------------------------------------


def _minutes(t: time) -> int:
    return t.hour * 60 + t.minute


def _smoothstep(x: float) -> float:
    x = min(max(x, 0.0), 1.0)
    return x * x * (3 - 2 * x)


def semester_progress(schedule: CampusSchedule, day: date) -> float:
    """0 during the first EARLY_WEEKS of the term, rising to 1 on LATE_ANCHOR and after."""
    decline_start = schedule.term_start + timedelta(weeks=config.EARLY_WEEKS)
    if day <= decline_start:
        return 0.0
    return min((day - decline_start) / (config.LATE_ANCHOR - decline_start), 1.0)


def semester_peak(profile: config.FacilityProfile, schedule: CampusSchedule, day: date) -> float:
    """Midday demand for this day of the semester: early_peak falling to late_peak."""
    progress = semester_progress(schedule, day)
    return profile.early_peak + (profile.late_peak - profile.early_peak) * progress


def full_by(profile: config.FacilityProfile, schedule: CampusSchedule, day: date) -> time:
    """When the garage reaches its plateau: earlier at the start of the term."""
    early, late = _minutes(profile.early_full_by), _minutes(profile.late_full_by)
    minutes = round(early + (late - early) * semester_progress(schedule, day))
    return time(minutes // 60, minutes % 60)


def weekday_load(schedule: CampusSchedule, facility: Facility, weekday: int) -> float:
    """Seats in class near this garage on this weekday, relative to its busiest weekday."""
    totals = [sum(c.seats for c in schedule.class_changes(facility, d)) for d in range(5)]
    return totals[weekday] / max(totals) if max(totals) else 0.0


def baseline_fill(profile: config.FacilityProfile, peak: float, plateau_at: time,
                  at: time) -> float:
    """Expected share occupied before class-change openings and noise."""
    now = _minutes(at)
    start, plateau = _minutes(config.DAY_START), _minutes(plateau_at)
    decline, end = _minutes(config.AFTERNOON_DECLINE_START), _minutes(config.DAY_END)

    if now <= plateau:
        return profile.base_fill + (peak - profile.base_fill) * _smoothstep(
            (now - start) / (plateau - start)
        )
    if now <= decline:
        return peak
    progress = min((now - decline) / (end - decline), 1.0)
    return peak * (1 - (1 - config.AFTERNOON_SHARE) * progress)


def class_change_opening(profile: config.FacilityProfile, schedule: CampusSchedule,
                         facility: Facility, day: date, at: time, scale: float) -> float:
    """Share of capacity freed by classes that just let out near this garage (A-1).

    Each class change frees space in proportion to its seats, relative to the
    term's largest class change, and refills over DISMISSAL_REFILL_MINUTES.
    """
    largest = schedule.largest_change(facility)
    if not largest:
        return 0.0
    now = _minutes(at)
    opening = 0.0
    for change in schedule.class_changes(facility, day.weekday(), day):
        since = now - _minutes(change.at)
        if 0 <= since < config.DISMISSAL_REFILL_MINUTES:
            size = profile.release * change.seats / largest * scale
            opening += size * (1 - since / config.DISMISSAL_REFILL_MINUTES)
    return opening


class SyntheticSource(OccupancySource):
    """Seeded, repeatable weekday counts driven by FAU's real class schedule.

    The schedule sets when each garage fills and when class changes free
    space; FACILITY_PROFILES sets how full it gets. Days outside the semester
    have no classes, so the garages stay at their base level. The same seed
    always produces the same data.
    """

    def __init__(self, seed: int, facilities: tuple[Facility, ...] = tuple(Facility),
                 schedule: CampusSchedule | None = None) -> None:
        self.seed = seed
        self.facilities = facilities
        self.schedule = schedule or campus_schedule()

    @property
    def dataset_version(self) -> str:
        return f"synthetic-{config.SYNTHETIC_GENERATOR_VERSION}-seed{self.seed}"

    def fetch(self, start: datetime, end: datetime) -> list[OccupancyRecord]:
        records: list[OccupancyRecord] = []
        day = start.date()
        while day <= end.date():
            if day.weekday() < 5:  # weekdays only
                for facility in self.facilities:
                    records.extend(
                        r for r in self._day(facility, day) if start <= r.timestamp < end
                    )
            day += timedelta(days=1)
        return sorted(records, key=lambda r: (r.timestamp, r.facility.value))

    def _day(self, facility: Facility, day: date) -> list[OccupancyRecord]:
        profile = config.FACILITY_PROFILES[facility.value]
        # A string seed is hashed the same way on every run and platform.
        rng = random.Random(f"{self.seed}:{facility.value}:{day.isoformat()}")

        if self.schedule.in_session(day):
            load = weekday_load(self.schedule, facility, day.weekday())
            peak = profile.base_fill + (semester_peak(profile, self.schedule, day)
                                        - profile.base_fill) * load
            scale = (peak - profile.base_fill) / (profile.early_peak - profile.base_fill)
            plateau_at = full_by(profile, self.schedule, day)
        else:
            peak, scale, plateau_at = profile.base_fill, 0.0, profile.late_full_by

        step = timedelta(minutes=config.SYNTHETIC_INTERVAL_MINUTES)
        moment = datetime.combine(day, config.DAY_START)
        last = datetime.combine(day, config.DAY_END)
        readings: list[OccupancyRecord] = []
        while moment <= last:
            at = moment.time()
            fill = baseline_fill(profile, peak, plateau_at, at)
            if scale:
                fill -= class_change_opening(profile, self.schedule, facility, day, at, scale)
            fill += rng.gauss(0, profile.noise)
            occupied = round(min(max(fill, 0.0), 1.0) * profile.capacity)
            readings.append(
                OccupancyRecord(
                    facility=facility,
                    timestamp=moment,
                    occupied=occupied,
                    capacity=profile.capacity,
                    source=DataSource.SYNTHETIC,
                    dataset_version=self.dataset_version,
                )
            )
            moment += step
        return readings
