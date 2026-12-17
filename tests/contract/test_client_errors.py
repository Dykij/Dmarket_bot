"""How the real client reacts to DMarket error answers received over HTTP."""

from __future__ import annotations

import pytest
import tenacity

from src.api.dmarket_api_client import DMarketAPIClient
from src.api.dmarket_api_client import core as client_core
from src.api.dmarket_api_client.exceptions import DMarketResponseError
from tests.contract.conftest import FakeDMarket
from tests.fixtures import dmarket_v2 as dm

BALANCE = "/account/v1/balance"
CREATE = "/marketplace-api/v2/offers:batchCreate"
OFFER = [{"asset_id": "a1", "price_usd": 10.0}]


@pytest.mark.parametrize("status", [401, 403])
@pytest.mark.parametrize("dry_run", [True, False])
async def test_rejected_key_is_never_hidden(
    client: DMarketAPIClient, dmarket: FakeDMarket, monkeypatch: pytest.MonkeyPatch, status: int, dry_run: bool
) -> None:
    """Neither the cached balance nor the paper balance may replace a 401/403."""
    dmarket.answer("GET", BALANCE, dm.balance(4391), (status, {"code": "Unauthorized", "message": "bad key"}))
    assert await client.get_real_balance() == 43.91
    monkeypatch.setattr(client_core.Config, "DRY_RUN", dry_run)
    monkeypatch.setenv("DRY_RUN_BALANCE_FALLBACK", "1000")
    with pytest.raises(DMarketResponseError) as err:
        await client.get_real_balance()
    assert err.value.status == status
    assert len(dmarket.requests) == 2  # no retry: the same key would be rejected again


@pytest.mark.parametrize("status", [400, 404, 409])
async def test_client_errors_are_not_retried(client: DMarketAPIClient, dmarket: FakeDMarket, status: int) -> None:
    dmarket.answer("GET", BALANCE, (status, {"code": "BadRequest", "message": "limit: value is required"}))
    with pytest.raises(DMarketResponseError) as err:
        await client.make_request("GET", BALANCE)
    assert (err.value.status, err.value.dm_code) == (status, "BadRequest")
    assert len(dmarket.requests) == 1


@pytest.mark.parametrize("status", [429, 500, 503])
async def test_read_recovers_after_a_temporary_error(
    client: DMarketAPIClient, dmarket: FakeDMarket, status: int
) -> None:
    dmarket.answer("GET", BALANCE, (status, "busy"), dm.balance(4391))
    assert await client.get_real_balance() == 43.91
    assert len(dmarket.requests) == 2


async def test_listing_is_repeated_after_429_only(client: DMarketAPIClient, dmarket: FakeDMarket) -> None:
    """429 = not processed, safe to repeat. 500 = unknown, repeating could list or buy twice."""
    dmarket.answer("POST", CREATE, (429, "slow down"), dm.batch_result(("o1", "a1")))
    assert (await client.batch_create_offers_v2(OFFER))["offers"]
    assert len(dmarket.requests) == 2

    dmarket.answer("POST", CREATE, (500, "oops"))
    with pytest.raises(DMarketResponseError):
        await client.batch_create_offers_v2(OFFER)
    assert len(dmarket.requests) == 3


async def test_server_down_raises_without_a_made_up_balance(
    client: DMarketAPIClient, dmarket: FakeDMarket, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(client_core.Config, "DRY_RUN", True)
    monkeypatch.delenv("DRY_RUN_BALANCE_FALLBACK", raising=False)
    dmarket.answer("GET", BALANCE, (503, "down"))
    with pytest.raises(tenacity.RetryError):
        await client.get_real_balance()
    assert len(dmarket.requests) == 3


async def test_breaker_stops_requests_after_repeated_failures(
    client: DMarketAPIClient, dmarket: FakeDMarket
) -> None:
    dmarket.answer("GET", BALANCE, (500, "down"))
    for _ in range(4):
        with pytest.raises((tenacity.RetryError, DMarketResponseError, client_core.CircuitOpenError)):
            await client.make_request("GET", BALANCE)
    assert len(dmarket.requests) == 5  # fail_threshold


async def test_html_instead_of_json_is_an_error(client: DMarketAPIClient, dmarket: FakeDMarket) -> None:
    dmarket.answer("GET", BALANCE, (200, "<html>maintenance</html>"))
    with pytest.raises(ValueError):
        await client.make_request("GET", BALANCE)


@pytest.mark.parametrize("secret", ["", "not-hex" * 10])
async def test_no_key_means_no_request(
    client: DMarketAPIClient, dmarket: FakeDMarket, monkeypatch: pytest.MonkeyPatch, secret: str
) -> None:
    """Without a valid key the client refuses to sign instead of collecting 401 answers."""
    monkeypatch.setattr(client_core.Config, "DRY_RUN", True)
    keyless = DMarketAPIClient("00" * 32, secret, base_url=dmarket.url)
    with pytest.raises(RuntimeError):
        await keyless.make_request("GET", BALANCE)
    assert dmarket.requests == []
