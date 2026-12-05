"""Unit tests for src.utils.clock."""

from __future__ import annotations

import time
from datetime import date, datetime, timezone
from unittest.mock import patch

import pytest

from src.utils import clock


@pytest.fixture(autouse=True)
def _reset_clock():
    clock.clear()
    yield
    clock.clear()


def test_live_mode_matches_system_time():
    assert abs(clock.now_ts() - time.time()) <= 1.0
    assert abs(clock.monotonic_ts() - time.monotonic()) <= 1.0

    utc_now = clock.now_utc()
    assert utc_now.tzinfo == timezone.utc
    assert abs((utc_now - datetime.now(timezone.utc)).total_seconds()) <= 1.0

    local_now = clock.now_local()
    assert local_now.tzinfo is None
    assert abs((local_now - datetime.now()).total_seconds()) <= 1.0

    assert clock.today_date() == date.today()


def test_live_mode_respects_time_time_patch():
    with patch("time.time", return_value=123456.75):
        assert clock.now_ts() == 123456.75


def test_set_now_and_clear():
    ts = 1700000000.5
    clock.set_now(ts)
    assert clock.now_ts() == ts
    assert clock.monotonic_ts() == ts
    assert clock.now_utc() == datetime.fromtimestamp(ts, timezone.utc)
    assert clock.now_local() == datetime.fromtimestamp(ts)
    assert clock.today_date() == datetime.fromtimestamp(ts).date()

    clock.clear()
    assert abs(clock.now_ts() - time.time()) <= 1.0


def test_frozen_restores_previous_and_supports_nesting():
    assert abs(clock.now_ts() - time.time()) <= 1.0

    clock.set_now(100.0)
    with clock.frozen(200.0):
        assert clock.now_ts() == 200.0
        assert clock.monotonic_ts() == 200.0
        with clock.frozen(300.0):
            assert clock.now_ts() == 300.0
        assert clock.now_ts() == 200.0
    assert clock.now_ts() == 100.0


def test_frozen_restores_on_exception():
    clock.set_now(500.0)
    with pytest.raises(RuntimeError, match="boom"):
        with clock.frozen(999.0):
            assert clock.now_ts() == 999.0
            raise RuntimeError("boom")
    assert clock.now_ts() == 500.0

    clock.clear()
    with pytest.raises(RuntimeError, match="boom2"):
        with clock.frozen(888.0):
            assert clock.now_ts() == 888.0
            raise RuntimeError("boom2")
    assert abs(clock.now_ts() - time.time()) <= 1.0
