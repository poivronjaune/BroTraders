"""M0-T4: the real clock."""

import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from brotools.calendar import RealClock


def test_now_is_current_utc_time():
    before = datetime.now(UTC)
    now = RealClock().now()
    assert before <= now <= datetime.now(UTC)
    assert now.utcoffset() == timedelta(0)


def test_sleep_until_waits():
    clock = RealClock()
    target = clock.now() + timedelta(milliseconds=50)
    asyncio.run(clock.sleep_until(target))
    assert clock.now() >= target


def test_sleep_until_a_past_time_returns_at_once():
    clock = RealClock()
    asyncio.run(
        asyncio.wait_for(clock.sleep_until(clock.now() - timedelta(days=1)), 0.5)
    )


def test_sleep_until_needs_a_time_zone():
    with pytest.raises(ValueError, match="time zone"):
        asyncio.run(RealClock().sleep_until(datetime(2026, 1, 1)))
