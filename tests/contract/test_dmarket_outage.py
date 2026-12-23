"""An outage of DMarket is a pause for the bot, not a reason to stop (audit of 2026-12-23)."""

from __future__ import annotations

from typing import Any

import aiohttp
import pytest
from tenacity import RetryError

from src.api.dmarket_api_client import DMarketAPIClient
from src.risk.fatal_errors import classify
from tests.contract.conftest import FakeDMarket

BALANCE = ("GET", "/account/v1/balance")
CREATE = ("POST", "/marketplace-api/v2/offers:batchCreate")
CREATE_BODY = {"requests": [{"assetId": "a1", "priceCents": 100}]}


@pytest.mark.parametrize("answer", [(500, "down"), (429, "slow down"), "<html>maintenance</html>", ("cut",)])
async def test_unavailable_balance_does_not_stop_the_bot(
    client: DMarketAPIClient, dmarket: FakeDMarket, answer: Any
) -> None:
    dmarket.answer(*BALANCE, answer)
    with pytest.raises(Exception) as caught:  # noqa: B017  the class of the error is the point
        await client.get_real_balance()
    assert classify(caught.value) == "TRANSIENT"
    assert classify(ExceptionGroup("tasks", [caught.value])) == "TRANSIENT"


def test_a_bug_still_stops_the_bot() -> None:
    assert classify(KeyError("price")) == "FATAL"
    assert classify(ExceptionGroup("tasks", [TimeoutError(), KeyError("price")])) == "FATAL"
    assert classify(ExceptionGroup("tasks", [TimeoutError(), ValueError("x")])) == "UNKNOWN"
    assert classify(RetryError(None)) == "UNKNOWN"  # type: ignore[arg-type]  # nothing to unwrap


async def test_cut_off_answer_is_read_again(client: DMarketAPIClient, dmarket: FakeDMarket) -> None:
    dmarket.answer(*BALANCE, ("cut",), {"usd": "100"})
    assert await client.make_request(*BALANCE) == {"usd": "100"}


async def test_cut_off_listing_is_a_failure_and_is_not_repeated(
    client: DMarketAPIClient, dmarket: FakeDMarket
) -> None:
    dmarket.answer(*CREATE, ("cut",))
    with pytest.raises(aiohttp.ClientPayloadError):
        await client.make_request(*CREATE, body=CREATE_BODY)
    assert client._breakers["trade"].consecutive_failures == 1
    assert len(dmarket.requests) == 1
