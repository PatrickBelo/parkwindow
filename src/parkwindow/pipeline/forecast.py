"""C9 Forecast job.

Implements Section 7.5, rules 1-3, kept deliberately simple so every number
can be checked by hand:

1. Probability: for each facility, weekday, and 10-minute arrival slot from
   7:00 to 14:50, the share of the last HISTORY_WEEKS matching weekdays on
   which at least FREE_SPACE_MARGIN spaces were free within
   PARK_SEARCH_MINUTES of the slot start (FR-04).
2. Confidence: High, Medium, or Low from the probability and how much
   history backs it.
3. Turnover flag: more spaces free than in the previous slot, right after a
   class change; the flag names that class change (FR-05).

Readings flagged as a stuck counter are never used (FR-13). Results are saved
as a Draft model version that commuters cannot see until a reviewer
validates it (NFR-07).
"""

from __future__ import annotations

import sqlite3
from collections import defaultdict
from datetime import date, datetime, time, timedelta

from parkwindow import config, db
from parkwindow.pipeline.schedule import campus_schedule
from parkwindow.text import clock
from parkwindow.models import (
    Confidence,
    DataSource,
    Facility,
    Forecast,
    ModelStatus,
    ModelVersion,
    OccupancyRecord,
)

SlotKey = tuple[Facility, int, time]


def forecast_slots() -> list[time]:
    """Arrival slots from DAY_START up to (not including) DAY_END: 48 by default."""
    slots, moment = [], datetime.combine(date.min, config.DAY_START)
    end = datetime.combine(date.min, config.DAY_END)
    while moment < end:
        slots.append(moment.time())
        moment += timedelta(minutes=config.SLOT_MINUTES)
    return slots


def classify(probability: float, samples: int, atypical: bool = False) -> Confidence:
    """Section 7.5, rule 2."""
    if samples < config.HISTORY_WEEKS or probability < config.MEDIUM_CONFIDENCE:
        return Confidence.LOW
    if probability >= config.HIGH_CONFIDENCE and not atypical:
        return Confidence.HIGH
    return Confidence.MEDIUM  # also the cap during atypical periods (FR-09)


def dismissal_before(facility: Facility, weekday: int, slot: time) -> time | None:
    """The largest class change near this garage in the TURNOVER_LOOKBACK_MINUTES up to
    this slot, if it freed at least CLASS_CHANGE_MIN_SEATS seats (FAU class schedule)."""
    slot_minutes = slot.hour * 60 + slot.minute
    recent = [
        change for change in campus_schedule().class_changes(facility, weekday)
        if change.seats >= config.CLASS_CHANGE_MIN_SEATS
        and 0 <= slot_minutes - (change.at.hour * 60 + change.at.minute)
        <= config.TURNOVER_LOOKBACK_MINUTES
    ]
    return max(recent, key=lambda change: change.seats).at if recent else None


def _window(readings: list[OccupancyRecord], day: date, slot: time) -> list[OccupancyRecord]:
    start = datetime.combine(day, slot)
    end = start + timedelta(minutes=config.PARK_SEARCH_MINUTES)
    return [r for r in readings if start <= r.timestamp < end]


def build_forecasts(
    records: list[OccupancyRecord], as_of: date, model_id: str
) -> tuple[list[Forecast], dict[SlotKey, int]]:
    """Pure forecasting step: records in, forecasts out. No database access."""
    by_day: dict[tuple[Facility, date], list[OccupancyRecord]] = defaultdict(list)
    for record in records:
        if record.timestamp.date() <= as_of:
            by_day[(record.facility, record.timestamp.date())].append(record)

    forecasts: list[Forecast] = []
    samples: dict[SlotKey, int] = {}
    slots = forecast_slots()

    for facility in Facility:
        for weekday in range(5):
            history = sorted(
                (d for (f, d) in by_day if f is facility and d.weekday() == weekday),
                reverse=True,
            )[: config.HISTORY_WEEKS]

            mean_available: dict[time, float | None] = {}
            for slot in slots:
                hits, used, available_seen = 0, 0, []
                for day in history:
                    window = _window(by_day[(facility, day)], day, slot)
                    if not window:
                        continue  # no reading for this slot that day
                    used += 1
                    best = max(r.available for r in window)
                    available_seen.append(best)
                    hits += best >= config.FREE_SPACE_MARGIN
                probability = hits / used if used else 0.0
                mean_available[slot] = sum(available_seen) / used if used else None

                previous = mean_available.get(
                    (datetime.combine(date.min, slot) - timedelta(minutes=config.SLOT_MINUTES)).time()
                )
                dismissal = dismissal_before(facility, weekday, slot)
                more_free = (
                    previous is not None
                    and mean_available[slot] is not None
                    and mean_available[slot] > previous
                )
                flag = bool(dismissal and more_free)

                forecasts.append(
                    Forecast(
                        facility=facility,
                        weekday=weekday,
                        slot_start=slot,
                        probability=round(probability, 3),
                        confidence=classify(probability, used),
                        turnover_flag=flag,
                        model_version=model_id,
                        dismissal_note=(
                            f"spaces open after the {clock(dismissal)} class change" if flag else None
                        ),
                    )
                )
                samples[(facility, weekday, slot)] = used

    return forecasts, samples


def run_forecast(
    conn: sqlite3.Connection,
    as_of: date,
    sources: tuple[DataSource, ...] = (DataSource.SYNTHETIC,),
) -> ModelVersion:
    """Forecast from stored readings up to as_of and save a Draft model version."""
    records = [
        r for r in db.load_occupancy(conn)  # stuck readings already excluded
        if r.source in sources and r.timestamp.date() <= as_of
    ]
    if not records:
        raise ValueError(f"No usable {', '.join(s.value for s in sources)} readings up to {as_of}")

    model_id = db.next_model_id(conn)
    forecasts, samples = build_forecasts(records, as_of, model_id)
    days = sorted({r.timestamp.date() for r in records})
    model = ModelVersion(
        id=model_id,
        created=datetime.now(),
        data_start=days[0],
        data_end=days[-1],
        status=ModelStatus.DRAFT,
    )
    dataset_version = "+".join(sorted({r.dataset_version for r in records}))
    db.save_model(conn, model, dataset_version, forecasts, samples)
    db.audit(conn, "forecast_created", "forecast",
             f"{model_id} from {days[0]} to {days[-1]} ({dataset_version}), status draft")
    return model
