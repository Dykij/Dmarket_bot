"""An error of the client holds neither the API key nor the request signature (fake key, local server)."""

from __future__ import annotations

import traceback
from typing import Any

import aiohttp
import pytest
import tenacity

from src.api.dmarket_api_client import DMarketAPIClient
from src.api.dmarket_api_client.backoff import CircuitBreaker
from src.api.dmarket_api_client.exceptions import DMarketResponseError
from tests.contract.conftest import FakeDMarket

BALANCE = ("GET", "/account/v1/balance")
REFUSAL = {"code": "Refused", "message": "not today"}


@pytest.fixture
def secrets(client: DMarketAPIClient, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The API key and every signature the client makes."""
    known = [client.public_key]
    sign = client._generate_signature

    def spy(*args: str) -> str:
        known.append(sign(*args))
        return known[-1]

    monkeypatch.setattr(client, "_generate_signature", spy)
    return known


@pytest.fixture
def breaker_errors(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    """Every error the circuit breakers receive."""
    received: list[Any] = []
    record = CircuitBreaker.record_failure

    def spy(self: CircuitBreaker, err: Exception) -> None:
        received.append(err)
        record(self, err)

    monkeypatch.setattr(CircuitBreaker, "record_failure", spy)
    return received


async def _refused(client: DMarketAPIClient) -> aiohttp.ClientResponseError:
    """The error of a refused request; after the retries, that of the last attempt."""
    with pytest.raises((aiohttp.ClientResponseError, tenacity.RetryError)) as caught:
        await client.make_request(*BALANCE)
    error: Any = caught.value
    if isinstance(error, tenacity.RetryError):
        error = error.last_attempt.exception()
    assert isinstance(error, aiohttp.ClientResponseError)
    return error


def _leaks(error: aiohttp.ClientResponseError, secrets: list[str]) -> list[str]:
    """Where the error shows or stores the key or a signature."""
    assert len(secrets) > 1  # the request was signed
    places = {
        "repr": repr(error),
        "str": str(error),
        "args": repr(error.args),
        "traceback": "".join(traceback.format_exception(error)),
        "request_info": repr(error.request_info),
        "history": repr([answer.request_info for answer in error.history]),
    }
    return [place for place, text in places.items() if any(secret in text for secret in secrets)]


@pytest.mark.parametrize("status", [400, 401, 429, 500])
async def test_error_holds_no_key_and_no_signature(
    client: DMarketAPIClient, dmarket: FakeDMarket, secrets: list[str], status: int
) -> None:
    dmarket.answer(*BALANCE, (status, REFUSAL))
    assert _leaks(await _refused(client), secrets) == []


@pytest.mark.parametrize("status", [401, 429, 500])  # 400 is not reported to the breaker
async def test_breaker_receives_no_key_and_no_signature(
    client: DMarketAPIClient, dmarket: FakeDMarket, secrets: list[str], breaker_errors: list[Any], status: int
) -> None:
    dmarket.answer(*BALANCE, (status, REFUSAL))
    await _refused(client)
    assert {error.status for error in breaker_errors} == {status}
    assert [_leaks(error, secrets) for error in breaker_errors] == [[]] * len(breaker_errors)


async def test_error_after_a_redirect_holds_no_key_and_no_signature(
    client: DMarketAPIClient, dmarket: FakeDMarket, secrets: list[str]
) -> None:
    """Every answer in `history` holds the headers of its own request."""
    dmarket.answer(*BALANCE, ("redirect",), (400, REFUSAL))
    error = await _refused(client)
    assert (type(error), error.status, len(dmarket.requests)) == (DMarketResponseError, 400, 2)
    assert _leaks(error, secrets) == []


async def test_endless_redirect_keeps_its_error_type_without_the_key(
    client: DMarketAPIClient, dmarket: FakeDMarket, secrets: list[str]
) -> None:
    """aiohttp raises this one itself, before the client sees an answer."""
    dmarket.answer(*BALANCE, ("redirect",))
    error = await _refused(client)
    assert type(error) is aiohttp.TooManyRedirects
    assert _leaks(error, secrets) == []


@pytest.mark.parametrize(
    ("status", "prefix"),
    [
        (400, "DMarket API Error"),
        (401, "Authentication failed (401)"),
        (429, "DMarket API Error"),
        (500, "DMarket API Error"),
    ],
)
async def test_the_rest_of_the_error_is_kept(
    client: DMarketAPIClient, dmarket: FakeDMarket, status: int, prefix: str
) -> None:
    dmarket.answer(*BALANCE, (status, REFUSAL))
    error = await _refused(client)
    assert type(error) is DMarketResponseError
    assert (error.status, error.dm_code, error.dm_message, error.dm_body) == (status, "Refused", "not today", REFUSAL)
    assert error.message == f'{prefix}: {{"code": "Refused", "message": "not today"}}'
    assert error.headers is not None
    assert error.headers["Content-Type"] == "application/json; charset=utf-8"
    url = dmarket.url + BALANCE[1]
    assert (error.request_info.method, str(error.request_info.url), str(error.request_info.real_url)) == ("GET", url, url)
    assert error.args == (error.request_info, error.history)
