"""fee_utils edge cases that the mutation check found untested (scripts/mutation_check.py).

- a schedule fraction of exactly 0 or 1 is not trusted: the 10% unknown rate applies;
- a failed refresh is retried after _RETRY_SECONDS, neither sooner nor later.
"""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest

from src.utils import clock, fee_utils
from src.utils.fee_schedule import parse_customized_fees
from src.utils.fee_utils import get_sell_fee_rate, refresh_fee_schedule, set_fee_schedule

NOW = 1_796_000_000.0


@pytest.fixture(autouse=True)
def _fixed_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(clock, "now_ts", lambda: NOW)
    set_fee_schedule(None)


@pytest.mark.parametrize("fraction", ["0", "1"])
def test_fee_of_exactly_zero_or_one_falls_back_to_unknown_rate(fraction: str) -> None:
    set_fee_schedule(parse_customized_fees({"defaultFee": {"minAmount": 1, "fraction": fraction}}))
    assert get_sell_fee_rate("Any title", 10.0) == fee_utils.UNKNOWN_FEE_RATE


def test_fee_just_inside_the_range_is_used() -> None:
    set_fee_schedule(parse_customized_fees({"defaultFee": {"minAmount": 1, "fraction": "0.02"}}))
    assert get_sell_fee_rate("Any title", 10.0) == pytest.approx(0.02)


@pytest.mark.asyncio
async def test_failed_refresh_is_retried_after_exactly_the_retry_interval(monkeypatch) -> None:
    client = AsyncMock()
    client.get_customized_fees_all.side_effect = RuntimeError("network down")

    await refresh_fee_schedule(client, "a8db")
    assert client.get_customized_fees_all.await_count == 1

    monkeypatch.setattr(clock, "now_ts", lambda: NOW + fee_utils._RETRY_SECONDS - 1)
    await refresh_fee_schedule(client, "a8db")
    assert client.get_customized_fees_all.await_count == 1, "retried too early"

    monkeypatch.setattr(clock, "now_ts", lambda: NOW + fee_utils._RETRY_SECONDS)
    await refresh_fee_schedule(client, "a8db")
    assert client.get_customized_fees_all.await_count == 2, "retry must not wait longer"


def test_junk_entry_in_reduced_fees_keeps_the_rest_of_the_schedule() -> None:
    """Found by fuzzing: a null entry used to raise and drop the whole refresh."""
    from src.utils.fee_schedule import parse_customized_fees as parse

    resp = {
        "defaultFee": {"minAmount": 1, "fraction": "0.1"},
        "reducedFees": [
            None,
            "junk",
            {"title": "Good", "fraction": "0.02", "minPrice": 0, "maxPrice": 9999, "expiresAt": 9_999_999_999},
        ],
    }
    set_fee_schedule(parse(resp))
    assert get_sell_fee_rate("Good", 10.0, at=NOW) == pytest.approx(0.02)
    assert get_sell_fee_rate("Other", 10.0, at=NOW) == pytest.approx(0.1)
