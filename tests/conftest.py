"""Shared fixtures: an in-memory database loaded with known data."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

from parkwindow import db
from parkwindow.pipeline.ingestion import run_ingestion
from parkwindow.pipeline.sources import HandLoggedCsvSource, SyntheticSource

REAL_HAND_LOG = Path(__file__).resolve().parents[1] / "data" / "hand_logged" / "hand_log.csv"

# Four full weeks of synthetic weekdays, Mon 2026-10-26 to Fri 2026-11-20.
SYNTHETIC_START = datetime(2026, 10, 26)
SYNTHETIC_END = datetime(2026, 11, 21)


@pytest.fixture
def conn():
    connection = db.connect(":memory:")
    yield connection
    connection.close()


@pytest.fixture
def loaded(conn):
    """Database with 4 weeks of synthetic data plus the real hand log."""
    run_ingestion(conn, SyntheticSource(42), SYNTHETIC_START, SYNTHETIC_END)
    run_ingestion(conn, HandLoggedCsvSource(REAL_HAND_LOG), datetime.min, datetime.max)
    return conn
