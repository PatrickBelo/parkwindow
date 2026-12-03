"""C6 Explanation service (FR-08).

Every recommendation gets a short plain-language explanation built only from
the forecast values behind it, so it can never state a time, number, or
garage the forecast does not support.

Scope decision: the prototype uses template sentences only. A generative
model would only reword them, at the cost of more code, a network
dependency, and a claim check to keep it from inventing numbers.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import time

from parkwindow.models import ExplanationSource
from parkwindow.text import WEEKDAY_NAMES, clock, facility_name

@dataclass(frozen=True)
class ExplanationInput:
    """The only values an explanation may use (NFR-08: no personal data)."""

    facility: str
    arrive_by: time
    probability: float
    weekday: int
    history_days: int
    turnover_note: str | None
    fallback: bool  # no slot met the target likelihood


def template_explanation(data: ExplanationInput) -> str:
    place = facility_name(data.facility)
    day = WEEKDAY_NAMES[data.weekday]
    chance = f"{data.probability:.0%}"
    if data.fallback:
        return (
            f"No arrival time at {place} reached the target chance of a space on {day}s, "
            f"so plan on your usual buffer. The best chance was {chance}."
        )
    sentence = (
        f"Arriving at {place} by {clock(data.arrive_by)} found a space within 10 minutes "
        f"on {chance} of the last {data.history_days} {day}s."
    )
    if data.turnover_note:
        sentence += f" {data.turnover_note[0].upper()}{data.turnover_note[1:]}."
    return sentence


def explain(data: ExplanationInput) -> tuple[str, ExplanationSource]:
    """The explanation and where it came from (always a template in this prototype)."""
    return template_explanation(data), ExplanationSource.TEMPLATE
