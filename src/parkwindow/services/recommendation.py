"""C4 Recommendation service (FR-06, FR-09).

Section 7.5, rule 5:
- Read Validated forecasts only (NFR-07).
- Filter garages through the permit rules first (FR-07).
- The arrival slot is the latest slot whose chance of a space meets the
  target (default 80%) and still leaves PARK_SEARCH_MINUTES plus the walk
  before class. Depart-by = arrival slot minus drive time.
- Prefer the commuter's garage, but switch to another allowed garage when it
  never meets the target or when another lets them leave at least
  SWITCH_GAIN_MINUTES later. If none meets it, return a Low-confidence
  result with the commuter's usual buffer instead of guessing.
- Warn when the forecast's data is stale, and during the first weeks of the
  semester, when confidence is capped at Medium (FR-09).
"""

from __future__ import annotations

import sqlite3
import uuid
from datetime import date, datetime, time, timedelta

from parkwindow import config, db
from parkwindow.models import (
    Confidence,
    Facility,
    Forecast,
    Permit,
    Recommendation,
    ScheduleEntry,
)
from parkwindow.pipeline.forecast import forecast_slots
from parkwindow.pipeline.schedule import campus_schedule
from parkwindow.services.explanation import ExplanationInput, explain
from parkwindow.text import clock, facility_name
from parkwindow.services.permits import allowed_facilities


class NoValidatedModel(Exception):
    """No reviewer-approved forecast exists yet."""


class OutsideForecastWindow(Exception):
    """The class time falls outside what the forecast covers."""


def _shift(t: time, minutes: int) -> time:
    return (datetime.combine(date.min, t) + timedelta(minutes=minutes)).time()


def _minutes_between(earlier: time, later: time) -> int:
    return (later.hour * 60 + later.minute) - (earlier.hour * 60 + earlier.minute)


def _duration(minutes: int) -> str:
    hours, rest = divmod(minutes, 60)
    if not hours:
        return f"{rest} minutes"
    return f"{hours} hour{'s' if hours > 1 else ''}" + (f" {rest} minutes" if rest else "")


def recommend(
    conn: sqlite3.Connection,
    entry: ScheduleEntry,
    entry_id: str,
    permit: Permit = Permit.BLUE,
    target: float = config.TARGET_LIKELIHOOD,
    today: date | None = None,
) -> Recommendation:
    model = db.latest_validated_model(conn)
    if model is None:
        raise NoValidatedModel("No forecast has been approved by a reviewer yet.")
    if entry.weekday > 4:
        raise OutsideForecastWindow("ParkWindow forecasts weekdays only.")

    # The last moment to arrive and still search, park, and walk in on time.
    latest = _shift(entry.start_time, -(config.PARK_SEARCH_MINUTES + entry.walk_minutes))
    candidates = [s for s in forecast_slots() if s <= latest]
    if not candidates or latest >= config.DAY_END:
        raise OutsideForecastWindow(
            f"Forecasts cover garage arrivals from {clock(config.DAY_START)} to {clock(config.DAY_END)}, "
            f"and a {clock(entry.start_time)} class with {entry.walk_minutes} minutes of walking is outside them."
        )

    forecasts: dict[tuple[Facility, time], Forecast] = {
        (f.facility, f.slot_start): f
        for f in db.load_forecasts(conn, model.id)
        if f.weekday == entry.weekday
    }
    allowed = allowed_facilities(permit, latest)
    warnings: list[str] = []

    # The latest arrival slot that meets the target, for each allowed garage.
    latest_ok: dict[Facility, time] = {}
    for facility in allowed:
        for slot in reversed(candidates):
            if forecasts[(facility, slot)].probability >= target:
                latest_ok[facility] = slot
                break

    # Prefer the commuter's garage, unless another lets them leave much later.
    preferred = entry.preferred_facility
    chosen: tuple[Facility, time] | None = None
    if preferred in latest_ok:
        chosen = (preferred, latest_ok[preferred])
    others = {f: s for f, s in latest_ok.items() if f is not preferred}
    if others:
        other, other_slot = max(others.items(), key=lambda item: item[1])
        gain = _minutes_between(chosen[1], other_slot) if chosen else None
        if chosen is None:
            warnings.append(
                f"{facility_name(preferred.value)} is unlikely to have space in time, "
                f"so {facility_name(other.value)} is recommended instead."
            )
            chosen = (other, other_slot)
        elif gain >= config.SWITCH_GAIN_MINUTES:
            warnings.append(
                f"{facility_name(other.value)} lets you leave {_duration(gain)} later than "
                f"{facility_name(preferred.value)}, so it is recommended instead."
            )
            chosen = (other, other_slot)

    if chosen:
        facility, slot = chosen
        forecast = forecasts[(facility, slot)]
        others = [f for f in allowed if f is not facility]
        backup = max(others, key=lambda f: forecasts[(f, slot)].probability, default=None)
        arrive_by = slot
        depart_by = _shift(slot, -entry.drive_minutes)
        probability, confidence = forecast.probability, forecast.confidence
        turnover_note = forecast.dismissal_note if forecast.turnover_flag else None
        history_days = forecast.samples or config.HISTORY_WEEKS
        fallback = False
    else:
        facility = entry.preferred_facility
        backup = next((f for f in allowed if f is not facility), None)
        arrive_by = _shift(entry.start_time, -(entry.walk_minutes + config.USUAL_BUFFER_MINUTES))
        depart_by = _shift(arrive_by, -entry.drive_minutes)
        probability = max(forecasts[(facility, s)].probability for s in candidates)
        confidence = Confidence.LOW
        turnover_note = None
        history_days = config.HISTORY_WEEKS
        fallback = True
        warnings.append(
            f"No arrival time reaches a {target:.0%} chance of a space, "
            f"so this uses a {config.USUAL_BUFFER_MINUTES}-minute buffer."
        )

    today = today or date.today()
    age = (today - model.data_end).days
    if age > config.STALE_AFTER_DAYS:
        warnings.append(f"This forecast is based on data that is {age} days old.")

    term_start = campus_schedule().term_start
    if term_start <= today < term_start + timedelta(weeks=config.ATYPICAL_SEMESTER_WEEKS):
        warnings.append(
            "It is the first weeks of the semester, when garages are busiest and "
            "least predictable. Leave extra time."
        )
        if confidence is Confidence.HIGH:
            confidence = Confidence.MEDIUM

    explanation, source = explain(
        ExplanationInput(
            facility=facility.value,
            arrive_by=arrive_by,
            probability=probability,
            weekday=entry.weekday,
            history_days=history_days,
            turnover_note=turnover_note,
            fallback=fallback,
        )
    )

    recommendation = Recommendation(
        id=uuid.uuid4().hex[:12],
        entry_id=entry_id,
        depart_by=depart_by,
        arrive_by=arrive_by,
        facility=facility,
        backup_facility=backup,
        probability=probability,
        confidence=confidence,
        explanation=explanation,
        explanation_source=source,
        model_version=model.id,
        warnings=tuple(warnings),
    )
    db.save_recommendation(conn, recommendation)
    return recommendation
