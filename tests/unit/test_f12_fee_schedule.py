"""Tests for f12: FeeSchedule parser, customized-fees pagination, B9 rate limiter key, and F3 invariance."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from src.api.dmarket_api_client.core import DMarketAPIClient
from src.api.dmarket_api_client.rate_limiter import EndpointRateLimiter
from src.config import Config
from src.utils.fee_utils import get_sell_fee_rate, get_total_fee_rate

FIXTURE_PATH = Path(__file__).resolve().parents[1] / "fixtures" / "dmarket_customized_fees_sample.json"


def _load_sample() -> dict:
    return json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


# --- T1-T5: FeeSchedule & parse_customized_fees ---


def test_t1_parse_customized_fees():
    from src.utils.fee_schedule import FeeSchedule, parse_customized_fees

    sched = parse_customized_fees(_load_sample())
    assert isinstance(sched, FeeSchedule)
    assert sched.default_fraction == pytest.approx(0.1)
    assert sched.min_amount == 1
    assert "Fictional Rifle | Alpha (Field-Tested)" in sched.reduced
    entry = sched.reduced["Fictional Rifle | Alpha (Field-Tested)"][0]
    assert isinstance(entry.fraction, float)
    assert entry.fraction == pytest.approx(0.02)
    assert entry.min_price == 0
    assert entry.max_price == 50000
    assert entry.expires_at == 1796155200


def test_t2_fee_fraction_reduced_in_range_and_not_expired():
    from src.utils.fee_schedule import parse_customized_fees

    sched = parse_customized_fees(_load_sample())
    fee = sched.fee_fraction("Fictional Rifle | Alpha (Field-Tested)", price_cents=2500, now=1796000000)
    assert fee == pytest.approx(0.02)


def test_t3_fee_fraction_out_of_price_range_returns_default():
    from src.utils.fee_schedule import parse_customized_fees

    sched = parse_customized_fees(_load_sample())
    below = sched.fee_fraction("Fictional Pistol | Beta (Minimal Wear)", price_cents=50, now=1796000000)
    above = sched.fee_fraction("Fictional Pistol | Beta (Minimal Wear)", price_cents=15000, now=1796000000)
    assert below == pytest.approx(0.1)
    assert above == pytest.approx(0.1)


def test_t4_fee_fraction_expired_returns_default():
    from src.utils.fee_schedule import parse_customized_fees

    sched = parse_customized_fees(_load_sample())
    fee = sched.fee_fraction("Fictional Rifle | Alpha (Field-Tested)", price_cents=2500, now=1796155201)
    assert fee == pytest.approx(0.1)


def test_t5_fee_fraction_unknown_title_returns_default():
    from src.utils.fee_schedule import parse_customized_fees

    sched = parse_customized_fees(_load_sample())
    fee = sched.fee_fraction("Nonexistent Item | Gamma", price_cents=2500, now=1796000000)
    assert fee == pytest.approx(0.1)


# --- T6-T7: get_customized_fees_all pagination ---


@pytest.mark.asyncio
async def test_t6_get_customized_fees_all_pagination():
    client = DMarketAPIClient("0" * 64, "0" * 64)

    def _make_items(start: int, count: int) -> list[dict]:
        return [
            {
                "title": f"Item {i}",
                "fraction": "0.02",
                "minPrice": 0,
                "maxPrice": 50000,
                "expiresAt": 1796155200,
            }
            for i in range(start, start + count)
        ]

    pages = [
        {"defaultFee": {"minAmount": 1, "fraction": "0.1"}, "reducedFees": _make_items(0, 20)},
        {"defaultFee": {"minAmount": 1, "fraction": "0.1"}, "reducedFees": _make_items(20, 20)},
        {"defaultFee": {"minAmount": 1, "fraction": "0.1"}, "reducedFees": _make_items(40, 5)},
    ]
    client.make_request = AsyncMock(side_effect=pages)

    res = await client.get_customized_fees_all("a8db", page_limit=20, max_pages=100)

    assert client.make_request.await_count == 3
    offsets = [call.kwargs["params"]["offset"] for call in client.make_request.await_args_list]
    assert offsets == [0, 20, 40]
    assert len(res["reducedFees"]) == 45
    assert res["defaultFee"] == {"minAmount": 1, "fraction": "0.1"}


@pytest.mark.asyncio
async def test_t7_get_customized_fees_all_empty_and_max_pages():
    client = DMarketAPIClient("0" * 64, "0" * 64)
    client.make_request = AsyncMock(
        return_value={"defaultFee": {"minAmount": 1, "fraction": "0.1"}, "reducedFees": []}
    )
    res_empty = await client.get_customized_fees_all("a8db", page_limit=20, max_pages=100)
    assert client.make_request.await_count == 1
    assert res_empty["reducedFees"] == []

    full_page = {
        "defaultFee": {"minAmount": 1, "fraction": "0.1"},
        "reducedFees": [
            {"title": f"Item {i}", "fraction": "0.02", "minPrice": 0, "maxPrice": 50000, "expiresAt": 1796155200}
            for i in range(20)
        ],
    }
    client.make_request = AsyncMock(return_value=full_page)
    res_capped = await client.get_customized_fees_all("a8db", page_limit=20, max_pages=2)
    assert client.make_request.await_count == 2
    assert len(res_capped["reducedFees"]) == 40


# --- T8: B9 rate limiter key ---


@pytest.mark.asyncio
async def test_t8_rate_limiter_customized_fees_bucket():
    erl = EndpointRateLimiter()
    before = erl.status()
    assert "/exchange/v1/customized-fees" in before
    default_before = before["default"]["available"]
    custom_before = before["/exchange/v1/customized-fees"]["available"]

    await erl.acquire("/exchange/v1/customized-fees")
    after = erl.status()

    assert after["/exchange/v1/customized-fees"]["available"] < custom_before
    assert after["default"]["available"] == pytest.approx(default_before, abs=0.05)


# --- F3: Characterization tests (must PASS on HEAD) ---


@pytest.mark.asyncio
async def test_char_fee_rate_unchanged():
    assert Config.FEE_RATE == pytest.approx(0.05)
    assert get_sell_fee_rate() == pytest.approx(0.05)
    assert get_total_fee_rate() == pytest.approx(0.05)

    client = DMarketAPIClient("0" * 64, "0" * 64)
    assert await client.get_item_fee("a8db", "item_std", 1000, ask_count=0, bid_count=0) == pytest.approx(0.05)
    assert await client.get_item_fee("a8db", "item_liq", 1000, ask_count=60, bid_count=0) == pytest.approx(0.02)
    assert await client.get_item_fee_bulk("a8db", ["item_bulk"]) == {"item_bulk": 0.05}
