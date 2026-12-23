"""Circuit breaker and request slots of the client against a local server (ported 2026-12-23)."""

from __future__ import annotations

import asyncio
import time
from typing import Any

import aiohttp
import msgspec
import pytest

from src.api.dmarket_api_client import DMarketAPIClient
from src.api.dmarket_api_client.backoff import CircuitBreaker, CircuitState
from src.core.target_sniping.resale_results import _is_unknown_outcome
from tests.contract.conftest import FakeDMarket

BALANCE = ("GET", "/account/v1/balance")
CREATE = ("POST", "/marketplace-api/v2/offers:batchCreate")
CREATE_BODY = {"requests": [{"assetId": "a1", "priceCents": 100}]}


def _open(breaker: CircuitBreaker) -> None:
    """Five failures, and the cooldown is over: the next request is the probe."""
    for _ in range(breaker.fail_threshold):
        breaker.record_failure(RuntimeError("HTTP 500"))
    assert breaker.state is CircuitState.OPEN
    breaker.opened_at = time.time() - 10_000


@pytest.mark.parametrize("error", [TimeoutError(), aiohttp.ServerTimeoutError()])
def test_unanswered_requests_open_the_breaker(error: Exception) -> None:
    breaker = CircuitBreaker(name="t", fail_threshold=5)
    for _ in range(5):
        breaker.record_failure(error)
    assert breaker.state is CircuitState.OPEN


@pytest.mark.parametrize("error", [ConnectionResetError(), OSError("no route")])
def test_local_network_errors_do_not_open_the_breaker(error: Exception) -> None:
    breaker = CircuitBreaker(name="t", fail_threshold=5)
    for _ in range(10):
        breaker.record_failure(error)
    assert breaker.state is CircuitState.CLOSED


async def test_probe_answered_with_404_does_not_block_the_next_request(
    client: DMarketAPIClient, dmarket: FakeDMarket
) -> None:
    dmarket.answer(*BALANCE, (404, {"code": "NotFound"}), {"usd": "100"})
    _open(client._breakers["account"])
    with pytest.raises(aiohttp.ClientResponseError):
        await client.make_request(*BALANCE)
    assert await client.make_request(*BALANCE) == {"usd": "100"}
    assert client._breakers["account"].state is CircuitState.CLOSED


async def test_cancelled_probe_does_not_block_the_next_request(
    client: DMarketAPIClient, dmarket: FakeDMarket
) -> None:
    dmarket.answer(*BALANCE, ("hang",), {"usd": "100"})
    _open(client._breakers["account"])
    with pytest.raises(TimeoutError):
        await asyncio.wait_for(client.make_request(*BALANCE), 0.2)
    assert await client.make_request(*BALANCE) == {"usd": "100"}


async def test_request_started_before_the_probe_does_not_let_a_second_probe_through(
    client: DMarketAPIClient, dmarket: FakeDMarket, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only the probe itself may release the probe flag."""
    dmarket.answer(*BALANCE, (404, {"code": "NotFound"}))
    sign = client._prepare_request_params

    async def probe_starts_meanwhile(*args: Any) -> Any:
        _open(client._breakers["account"])
        assert client._breakers["account"].allow_request()
        return await sign(*args)

    monkeypatch.setattr(client, "_prepare_request_params", probe_starts_meanwhile)
    with pytest.raises(aiohttp.ClientResponseError):
        await client.make_request(*BALANCE)
    assert not client._breakers["account"].allow_request()


async def test_html_with_status_200_is_a_failure_with_unknown_outcome(
    client: DMarketAPIClient, dmarket: FakeDMarket
) -> None:
    dmarket.answer(*CREATE, "<html>maintenance</html>")
    with pytest.raises(msgspec.DecodeError) as caught:
        await client.make_request(*CREATE, body=CREATE_BODY)
    assert client._breakers["trade"].consecutive_failures == 1
    assert _is_unknown_outcome(caught.value)
    assert len(dmarket.requests) == 1  # a listing is never repeated blindly


async def test_request_is_signed_after_the_wait_for_a_slot(
    client: DMarketAPIClient, dmarket: FakeDMarket, monkeypatch: pytest.MonkeyPatch
) -> None:
    dmarket.answer(*BALANCE, {"usd": "100"})
    signed: list[str] = []
    sign = client._prepare_request_params

    async def spy(*args: Any) -> Any:
        signed.append("signed")
        return await sign(*args)

    monkeypatch.setattr(client, "_prepare_request_params", spy)
    for _ in range(3):
        await client._semaphore.acquire()
    request = asyncio.create_task(client.make_request(*BALANCE))
    await asyncio.sleep(0.1)
    assert signed == []
    for _ in range(3):
        client._semaphore.release()
    assert await request == {"usd": "100"}
    assert signed == ["signed"]


async def test_waiting_after_429_does_not_hold_a_request_slot(
    client: DMarketAPIClient, dmarket: FakeDMarket
) -> None:
    """Three requests wait out a 429; a fourth one must not wait with them."""
    limited = ("GET", "/marketplace-api/v2/user/inventory")
    query = {"gameId": "a8db", "limit": 50}
    dmarket.answer(*limited, *[(429, {"code": "TooMany"})] * 3, {"items": [], "total": "0"})
    dmarket.answer(*BALANCE, {"usd": "100"})
    client._backoff_delay = client._backoff_min = client._backoff_max = 1.0
    waiting = [asyncio.create_task(client.make_request(*limited, params=query)) for _ in range(3)]
    await asyncio.sleep(0.4)
    assert len(dmarket.requests) == 3

    started = time.monotonic()
    assert await client.make_request(*BALANCE) == {"usd": "100"}
    assert time.monotonic() - started < 0.4
    assert [r["items"] for r in await asyncio.gather(*waiting)] == [[], [], []]
