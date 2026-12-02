"""Shared wording helpers, so every screen and explanation reads the same way."""

from __future__ import annotations

from datetime import time

WEEKDAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def clock(t: time) -> str:
    """12-hour time without a leading zero: 9:50 AM."""
    return f"{(t.hour - 1) % 12 + 1}:{t.minute:02d} {'AM' if t.hour < 12 else 'PM'}"


def facility_name(value: str) -> str:
    """'garage_1' -> 'Garage 1'."""
    return value.replace("_", " ").title()
