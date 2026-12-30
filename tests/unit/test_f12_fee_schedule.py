"""Tests for f12: FeeSchedule parser, customized-fees pagination, B9 rate limiter key."""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.api.dmarket_api_client import fees
from src.api.dmarket_api_client.core import DMarketAPIClient
from src.api.dmarket_api_client.rate_limiter import EndpointRateLimiter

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


# --- T9-T12: a list longer than 2000 titles, reading stopped early ---

DEFAULT_FEE = {"minAmount": 1, "fraction": "0.1"}


def _fee_page(first: int, count: int = 20) -> dict:
    return {
        "defaultFee": DEFAULT_FEE,
        "reducedFees": [
            {"title": f"Item {i}", "fraction": "0.02", "minPrice": 0, "maxPrice": 50000, "expiresAt": 1796155200}
            for i in range(first, first + count)
        ],
    }


def _titles(res: dict) -> list[str]:
    return [item["title"] for item in res["reducedFees"]]


@pytest.fixture
def fee_log(monkeypatch) -> MagicMock:
    log = MagicMock()
    monkeypatch.setattr(fees, "logger", log)
    return log


@pytest.mark.asyncio
async def test_t9_reads_past_2000_titles_without_warning(fee_log):
    client = DMarketAPIClient("0" * 64, "0" * 64)
    pages = [_fee_page(n * 20) for n in range(101)] + [_fee_page(2020, 5)]
    client.make_request = AsyncMock(side_effect=pages)

    res = await client.get_customized_fees_all("a8db", page_limit=20)

    assert _titles(res) == [f"Item {i}" for i in range(2025)]
    assert res["defaultFee"] == DEFAULT_FEE
    fee_log.warning.assert_not_called()


@pytest.mark.asyncio
async def test_t10_spent_time_budget_keeps_the_pages_already_read(fee_log, monkeypatch):
    clock_s = 1000.0

    def page_in_30_seconds(*_, params):
        nonlocal clock_s
        clock_s += 30.0
        return _fee_page(params["offset"])

    # Only the clock of the module: asyncio reads time.monotonic too
    monkeypatch.setattr(fees, "clock", SimpleNamespace(monotonic_ts=lambda: clock_s))
    client = DMarketAPIClient("0" * 64, "0" * 64)
    client.make_request = AsyncMock(side_effect=page_in_30_seconds)

    res = await client.get_customized_fees_all("a8db", page_limit=20)

    assert _titles(res) == [f"Item {i}" for i in range(60)]  # 3 pages x 30 s = the default 90 s
    assert res["defaultFee"] == DEFAULT_FEE
    fee_log.warning.assert_called_once()
    assert "60 titles" in fee_log.warning.call_args.args[0]
    assert "90 s" in fee_log.warning.call_args.args[0]


@pytest.mark.asyncio
async def test_t11_max_pages_keeps_the_pages_already_read_and_warns(fee_log):
    client = DMarketAPIClient("0" * 64, "0" * 64)
    client.make_request = AsyncMock(side_effect=[_fee_page(0), _fee_page(20)])

    res = await client.get_customized_fees_all("a8db", page_limit=20, max_pages=2)

    assert _titles(res) == [f"Item {i}" for i in range(40)]
    assert res["defaultFee"] == DEFAULT_FEE
    fee_log.warning.assert_called_once()
    assert "40 titles" in fee_log.warning.call_args.args[0]
    assert "max_pages=2" in fee_log.warning.call_args.args[0]


# --- T12-T19: `complete` tells a whole list from a partial one ---


def _client(*pages) -> DMarketAPIClient:
    client = DMarketAPIClient("0" * 64, "0" * 64)
    client.make_request = AsyncMock(side_effect=pages)
    return client


@pytest.mark.asyncio
async def test_t12_reads_pages_of_100_up_to_the_short_one(fee_log):
    client = _client(_fee_page(0, 100), _fee_page(100, 100), _fee_page(200, 5))

    res = await client.get_customized_fees_all("a8db")

    sent = [call.kwargs["params"] for call in client.make_request.await_args_list]
    assert [(p["limit"], p["offset"]) for p in sent] == [(100, 0), (100, 100), (100, 200)]
    assert _titles(res) == [f"Item {i}" for i in range(205)]
    assert res.get("complete") is True
    fee_log.warning.assert_not_called()


@pytest.mark.asyncio
async def test_t13_failed_page_keeps_the_pages_already_read(fee_log):
    client = _client(_fee_page(0, 100), _fee_page(100, 100), RuntimeError("X-Api-Key: secret"))

    res = await client.get_customized_fees_all("a8db")

    assert _titles(res) == [f"Item {i}" for i in range(200)]
    assert res["defaultFee"] == DEFAULT_FEE
    assert res.get("complete") is False
    fee_log.warning.assert_called_once()
    text = fee_log.warning.call_args.args[0]
    assert "200 titles" in text
    assert "RuntimeError" in text
    assert "secret" not in text


NOT_A_FEE_LIST = [{}, None, {"defaultFee": {}, "reducedFees": []}, {"defaultFee": DEFAULT_FEE, "reducedFees": {}}]


@pytest.mark.asyncio
@pytest.mark.parametrize("answer", NOT_A_FEE_LIST)
async def test_t14_junk_page_is_a_failure_not_the_end_of_the_list(fee_log, answer):
    res = await _client(_fee_page(0, 100), answer).get_customized_fees_all("a8db")

    assert _titles(res) == [f"Item {i}" for i in range(100)]
    assert res.get("complete") is False
    fee_log.warning.assert_called_once()


@pytest.mark.asyncio
async def test_t15_failed_first_page_raises():
    with pytest.raises(RuntimeError, match="503"):
        await _client(RuntimeError("503")).get_customized_fees_all("a8db")


@pytest.mark.asyncio
@pytest.mark.parametrize("answer", NOT_A_FEE_LIST)
async def test_t16_junk_first_page_raises(answer):
    with pytest.raises(ValueError, match="customized-fees"):
        await _client(answer).get_customized_fees_all("a8db")


@pytest.mark.asyncio
@pytest.mark.parametrize("pages_before", [0, 1])
async def test_t17_hung_page_ends_with_the_time_budget(fee_log, pages_before):
    async def request(*_, params):
        if params["offset"] == pages_before * 100:
            await asyncio.sleep(1)
        return _fee_page(params["offset"], 100)

    client = DMarketAPIClient("0" * 64, "0" * 64)
    client.make_request = request
    reading = client.get_customized_fees_all("a8db", max_pages=2, time_budget_s=0.05)

    if pages_before == 0:
        with pytest.raises(TimeoutError):
            await reading
        return
    res = await reading
    assert _titles(res) == [f"Item {i}" for i in range(100)]
    assert res.get("complete") is False
    fee_log.warning.assert_called_once()


@pytest.mark.asyncio
async def test_t18_cancelled_reading_is_not_a_partial_list():
    second_page = asyncio.Event()

    async def request(*_, params):
        if params["offset"]:
            second_page.set()
            await asyncio.Event().wait()
        return _fee_page(0, 100)

    client = DMarketAPIClient("0" * 64, "0" * 64)
    client.make_request = request
    reading = asyncio.create_task(client.get_customized_fees_all("a8db"))
    await second_page.wait()
    reading.cancel()

    with pytest.raises(asyncio.CancelledError):
        await reading


@pytest.mark.asyncio
@pytest.mark.parametrize("last", [{"defaultFee": DEFAULT_FEE, "reducedFees": None}, {"defaultFee": DEFAULT_FEE}])
async def test_t19_page_without_titles_ends_the_list(fee_log, last):
    res = await _client(_fee_page(0, 100), last).get_customized_fees_all("a8db")

    assert _titles(res) == [f"Item {i}" for i in range(100)]
    assert res.get("complete") is True
    fee_log.warning.assert_not_called()


@pytest.mark.asyncio
async def test_t20_later_page_gets_only_the_rest_of_the_budget(fee_log, monkeypatch):
    clock_s = 1000.0

    async def request(*_, params):
        nonlocal clock_s
        if params["offset"]:
            await asyncio.sleep(3)
        clock_s += 1.0  # the first page takes 1 s of the budget without a real wait
        return _fee_page(0, 100)

    monkeypatch.setattr(fees, "clock", SimpleNamespace(monotonic_ts=lambda: clock_s))
    client = DMarketAPIClient("0" * 64, "0" * 64)
    client.make_request = request
    started_s = time.monotonic()

    res = await client.get_customized_fees_all("a8db", time_budget_s=1.05)

    # 0.05 s is left for the second page; the whole budget again would be 1.05 s
    assert time.monotonic() - started_s < 0.5
    assert _titles(res) == [f"Item {i}" for i in range(100)]
    assert res["complete"] is False
    fee_log.warning.assert_called_once()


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
