"""C5 permit rule engine (FR-07)."""

from __future__ import annotations

from datetime import time

import pytest

from parkwindow.models import Facility, Permit
from parkwindow.services.permits import allowed_facilities, may_park

MORNING, EVENING = time(10, 0), time(18, 30)


@pytest.mark.parametrize(
    "permit, section, arrival, allowed",
    [
        (Permit.BLUE, Permit.BLUE, MORNING, True),
        (Permit.BLUE, Permit.GREEN, MORNING, False),
        (Permit.BLUE, Permit.RED, MORNING, False),
        (Permit.BLUE, Permit.RED, time(17, 59), False),
        (Permit.BLUE, Permit.RED, time(18, 0), True),
        (Permit.RED, Permit.BLUE, MORNING, True),
        (Permit.RED, Permit.GREEN, MORNING, False),
        (Permit.GREEN, Permit.GREEN, MORNING, True),
        (Permit.GREEN, Permit.BLUE, MORNING, False),
        (Permit.GREEN, Permit.RED, EVENING, False),
    ],
)
def test_fr07_permit_rules(permit, section, arrival, allowed) -> None:
    assert may_park(permit, section, arrival) is allowed


def test_fr07_blue_permits_may_use_both_garages() -> None:
    assert allowed_facilities(Permit.BLUE, MORNING) == [Facility.GARAGE_1, Facility.GARAGE_2]


def test_fr07_green_permits_only_reach_garage_2_resident_floors() -> None:
    assert allowed_facilities(Permit.GREEN, MORNING) == [Facility.GARAGE_2]
