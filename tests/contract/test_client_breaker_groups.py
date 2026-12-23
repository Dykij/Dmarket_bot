"""One circuit breaker per endpoint group, against a local server (ported 2026-12-23)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from src.api.dmarket_api_client import DMarketAPIClient, backoff
from src.api.dmarket_api_client.backoff import BREAKER_GROUPS, CircuitOpenError, CircuitState, breaker_group
from tests.contract.conftest import FakeDMarket

BALANCE = ("GET", "/account/v1/balance")
CREATE = ("POST", "/marketplace-api/v2/offers:batchCreate")
CREATE_BODY = {"requests": [{"assetId": "a1", "priceCents": 100}]}
SALES = ("GET", "/trade-aggregator/v1/last-sales")
SALES_QUERY = {"gameId": "a8db", "title": "X"}


async def _fail(client: DMarketAPIClient, endpoint: tuple[str, str], times: int, **kwargs: Any) -> None:
    for _ in range(times):
        with pytest.raises(Exception):  # noqa: B017  the kind of failure does not matter here
            await client.make_request(*endpoint, **kwargs)


async def test_broken_sales_statistics_do_not_stop_selling(client: DMarketAPIClient, dmarket: FakeDMarket) -> None:
    dmarket.answer(*SALES, (500, "down"))
    dmarket.answer(*CREATE, {"offers": [{"id": "o1", "assetId": "a1"}], "failed": []})
    dmarket.answer(*BALANCE, {"usd": "100"})
    await _fail(client, SALES, 2, params=SALES_QUERY)  # up to three attempts each
    with pytest.raises(CircuitOpenError):
        await client.make_request(*SALES, params=SALES_QUERY)
    assert (await client.make_request(*CREATE, body=CREATE_BODY))["offers"]
    assert await client.make_request(*BALANCE) == {"usd": "100"}


async def test_rejected_key_stops_every_group(client: DMarketAPIClient, dmarket: FakeDMarket) -> None:
    dmarket.answer(*BALANCE, (401, {"code": "Unauthorized"}))
    await _fail(client, BALANCE, 5)
    with pytest.raises(CircuitOpenError):
        await client.make_request(*CREATE, body=CREATE_BODY)
    with pytest.raises(CircuitOpenError):
        await client.make_request(*SALES, params=SALES_QUERY)
    assert len(dmarket.requests) == 5


async def test_rejected_key_does_not_postpone_the_probe_of_an_open_group(
    client: DMarketAPIClient, dmarket: FakeDMarket
) -> None:
    trade = client._breakers["trade"]
    trade.state, trade.opened_at = CircuitState.OPEN, 123.0
    dmarket.answer(*BALANCE, (403, {"code": "Forbidden"}))
    await _fail(client, BALANCE, 1)
    assert (trade.opened_at, trade.current_cooldown) == (123.0, trade.base_cooldown)


def test_grouped_paths_are_the_paths_the_client_requests() -> None:
    """A renamed path would silently fall into the market group."""
    folder = Path(backoff.__file__).parent
    source = "".join(p.read_text(encoding="utf-8") for p in folder.glob("*.py") if p.name != "backoff.py")
    for path, group in backoff._GROUP_BY_PATH.items():
        assert f'"{path}"' in source, path
        assert group in BREAKER_GROUPS
    assert breaker_group("/marketplace-api/v2/offers") == "market"
    assert breaker_group("/marketplace-api/v1/aggregated-prices") == "market"


async def test_broken_sales_statistics_do_not_close_the_prices(client: DMarketAPIClient, dmarket: FakeDMarket) -> None:
    """Without prices the cycle ends before listing and the stop-loss."""
    dmarket.answer(*SALES, (500, "down"))
    await _fail(client, SALES, 2, params=SALES_QUERY)
    assert client._breakers["statistics"].state is CircuitState.OPEN
    assert client._breakers["market"].state is CircuitState.CLOSED


async def test_refused_public_data_does_not_stop_trading(client: DMarketAPIClient, dmarket: FakeDMarket) -> None:
    dmarket.answer(*SALES, (403, {"code": "Forbidden"}))
    dmarket.answer(*BALANCE, {"usd": "100"})
    for _ in range(5):
        await _fail(client, SALES, 1, params=SALES_QUERY)
        await client.make_request(*BALANCE)
    assert client._breakers["trade"].consecutive_failures == 0


@pytest.mark.parametrize("answer", [{"orderId": "1"}, (500, "down")])
async def test_balance_from_before_a_buy_is_not_reused(
    client: DMarketAPIClient, dmarket: FakeDMarket, monkeypatch: pytest.MonkeyPatch, answer: Any
) -> None:
    """Old cash plus the bought item raised the equity peak, and the next cycle saw a drawdown."""
    monkeypatch.delenv("DRY_RUN_BALANCE_FALLBACK", raising=False)
    dmarket.answer(*BALANCE, {"usd": "4300"}, (500, "down"))
    dmarket.answer("PATCH", "/exchange/v1/offers-buy", answer)
    assert await client.get_real_balance() == 43.0
    try:
        await client.buy_items([{"offerId": "o1", "price": {"amount": "500", "currency": "USD"}}])
    except Exception:  # noqa: BLE001  a lost answer may be a successful buy
        assert isinstance(answer, tuple)
    with pytest.raises(Exception, match="500|RetryError"):
        await client.get_real_balance()
