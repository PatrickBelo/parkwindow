"""Configuration and forecasting rules.

Forecasting constants come from Section 7.5 of the Solution Design Report and
are kept here so they can be tuned in one place (assumption A-4).
Runtime settings are read from environment variables or a local .env file.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import date, time

from dotenv import load_dotenv

# --- Forecasting rules (Section 7.5) ---------------------------------------

SLOT_MINUTES = 10                 # FR-04: 10-minute arrival slots
DAY_START = time(7, 0)            # FR-04: forecast window start
DAY_END = time(15, 0)             # FR-04: forecast window end
FREE_SPACE_MARGIN = 5             # A slot "has space" if at least this many are free
HISTORY_WEEKS = 4                 # Matching weekdays used per forecast
PARK_SEARCH_MINUTES = 10          # "Find a space within 10 minutes"
TARGET_LIKELIHOOD = 0.8           # FR-06 default target
USUAL_BUFFER_MINUTES = 30        # FR-06 fallback: the buffer commuters use today (interview)
SWITCH_GAIN_MINUTES = 30         # FR-06: switch garages if another lets you leave this much later
HIGH_CONFIDENCE = 0.8             # Confidence cutoffs
MEDIUM_CONFIDENCE = 0.5
TURNOVER_LOOKBACK_MINUTES = 15    # FR-05: dismissal must fall in this window
APPROVAL_THRESHOLD = 0.8          # NFR-02, NFR-07: minimum accuracy to approve
STALE_AFTER_DAYS = 7              # FR-09: data older than this triggers a warning
ATYPICAL_SEMESTER_WEEKS = 2       # FR-09: first weeks of a semester are atypical
LLM_TIMEOUT_SECONDS = 5           # I-7
MAX_EXPLANATION_SENTENCES = 2     # FR-08

# Permit rules (FR-07)
RED_LOTS_OPEN_AFTER = time(18, 0)

# --- Data quality (FR-13) ------------------------------------------------------
# On 2026-11-18 the FAU Parking app showed Garage 1 at exactly 879 available
# for 41 minutes during the weekday peak while Garage 2 kept changing.
# A run this long with no change is treated as a stuck counter.
STUCK_MIN_READINGS = 3
STUCK_MIN_SPAN_MINUTES = 30
PEAK_START = time(8, 0)
PEAK_END = time(14, 0)


# --- Facilities ------------------------------------------------------------------


@dataclass(frozen=True)
class FacilityProfile:
    """How full a garage gets, used by the synthetic generator.

    The class schedule decides *when* a garage fills and empties (class
    change times, busier and lighter weekdays). These values decide *how
    full*, and each one is cited to its source below.
    """

    capacity: int
    base_fill: float      # share occupied before classes and on days without classes
    early_peak: float     # midday demand in the first weeks of the semester;
                          # above 1.0 means more cars than spaces (cars circle)
    late_peak: float      # midday demand on LATE_ANCHOR, when attendance has dropped
    early_full_by: time   # when the plateau is reached in the first weeks
    late_full_by: time    # when the plateau is reached on LATE_ANCHOR
    release: float        # share of capacity freed by the term's largest class change
    noise: float          # random variation, share of capacity


FACILITY_PROFILES = {
    # Capacity from the FAU Parking app ("662 of 1022 spots available").
    # early_peak and early_full_by: assumptions from the Adam Hamadeh
    #   interview, not measured: in the first weeks Garage 1 is full for
    #   8am-2pm arrivals and he arrives 15-30 minutes early to find a space.
    #   1.08 means about 8% more cars than spaces on the busiest days.
    # late_peak and late_full_by: fitted to the 13 hand-logged readings on
    #   2026-12-03 (95-238 available, filling until about 12:40); the model
    #   is within 14 cars of them on average (tests/test_sources.py).
    "garage_1": FacilityProfile(
        capacity=1022, base_fill=0.30, early_peak=1.08, late_peak=0.93,
        early_full_by=time(9, 30), late_full_by=time(12, 0), release=0.06, noise=0.012,
    ),
    # Capacity is FAU's published design capacity (1,030 across five levels).
    # late_peak and late_full_by: fitted to the 4 readings on 2026-11-18
    #   (370-398 available; within 6 cars on average). The 2026-12-03 readings
    #   are excluded because the counter was stuck at 705.
    # early_peak and early_full_by: no evidence; assumed to change by the same
    #   amounts as Garage 1 (1.08 / 0.93 for the level).
    # base_fill is higher than Garage 1's because the top two floors are
    #   resident parking, occupied all day.
    "garage_2": FacilityProfile(
        capacity=1030, base_fill=0.35, early_peak=0.80, late_peak=0.69,
        early_full_by=time(9, 30), late_full_by=time(12, 0), release=0.04, noise=0.010,
    ),
}

# Attendance falls over the semester: the first EARLY_WEEKS are the peak
# (interview), and demand declines steadily to late_peak by LATE_ANCHOR,
# the day of the hand-logged Garage 1 readings.
EARLY_WEEKS = 3
LATE_ANCHOR = date(2026, 12, 3)

DISMISSAL_REFILL_MINUTES = 25      # how long a class-change opening takes to refill
AFTERNOON_DECLINE_START = time(13, 30)
AFTERNOON_SHARE = 0.85             # share of the plateau still parked at DAY_END
CLASS_CHANGE_MIN_SEATS = 300       # smaller class changes are not named in forecasts

SYNTHETIC_INTERVAL_MINUTES = 10
SYNTHETIC_GENERATOR_VERSION = "v2-schedule202608"


# --- Runtime settings --------------------------------------------------------


@dataclass(frozen=True)
class Settings:
    db_path: str
    occupancy_source: str
    hand_log_path: str
    synthetic_seed: int
    llm_api_key: str
    llm_model: str
    reviewer_password: str

    @property
    def llm_enabled(self) -> bool:
        """Without an API key, explanations fall back to templates."""
        return bool(self.llm_api_key)

    @classmethod
    def from_env(cls) -> "Settings":
        load_dotenv()
        source = os.getenv("OCCUPANCY_SOURCE", "synthetic")
        if source not in {"synthetic", "hand_logged"}:
            raise ValueError(f"Unknown OCCUPANCY_SOURCE: {source!r}")
        return cls(
            db_path=os.getenv("PARKWINDOW_DB_PATH", "data/parkwindow.db"),
            occupancy_source=source,
            hand_log_path=os.getenv("HAND_LOG_PATH", "data/hand_logged/hand_log.csv"),
            synthetic_seed=int(os.getenv("SYNTHETIC_SEED", "42")),
            llm_api_key=os.getenv("LLM_API_KEY", ""),
            llm_model=os.getenv("LLM_MODEL", ""),
            reviewer_password=os.getenv("REVIEWER_PASSWORD", ""),
        )
