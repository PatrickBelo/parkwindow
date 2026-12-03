"""C5 Permit rule engine (FR-07).

Runs before every recommendation, so ParkWindow can never point a commuter
at a space their permit does not allow.

Rules (FAU Parking and Transportation Services):
- A permit may always park in sections of its own color.
- Red permits (faculty and staff) may also park in blue sections.
- Blue permits may park in red sections only after 6pm.
- Green sections are for residents only.
"""

from __future__ import annotations

from datetime import time

from parkwindow import config
from parkwindow.models import Facility, Permit

# Permit colors with sections in each facility. Garage 2's 4th and 5th floors
# became resident (green) parking in Fall 2026; the lower floors stay blue.
FACILITY_SECTIONS: dict[Facility, tuple[Permit, ...]] = {
    Facility.GARAGE_1: (Permit.BLUE,),
    Facility.GARAGE_2: (Permit.BLUE, Permit.GREEN),
}


def may_park(permit: Permit, section: Permit, arrival: time) -> bool:
    if permit is section:
        return True
    if permit is Permit.RED and section is Permit.BLUE:
        return True
    if permit is Permit.BLUE and section is Permit.RED:
        return arrival >= config.RED_LOTS_OPEN_AFTER
    return False


def allowed_facilities(permit: Permit, arrival: time) -> list[Facility]:
    """Facilities with at least one section this permit may use at the arrival time."""
    return [
        facility
        for facility, sections in FACILITY_SECTIONS.items()
        if any(may_park(permit, section, arrival) for section in sections)
    ]
