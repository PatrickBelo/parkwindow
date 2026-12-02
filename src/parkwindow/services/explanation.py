"""C6 Explanation service (interface I-7).

Every recommendation gets a short plain-language explanation built only from
forecast values (FR-08). This module currently provides the template
explanation, which is also the fallback when the LLM is unavailable.

Build step 6 adds the LLM path:
- Send only forecast and recommendation values to the LLM (NFR-08).
- Check that every time, number, and facility in the reply appears in that
  input; on any miss, timeout, or missing API key, use the template.
- Log every fallback to the audit log.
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
    """Template only until build step 6 adds the LLM path."""
    return template_explanation(data), ExplanationSource.TEMPLATE
