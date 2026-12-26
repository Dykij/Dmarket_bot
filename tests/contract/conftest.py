"""A local HTTP server that plays DMarket: checks the signature and the spec of every request.

The real DMarketAPIClient talks to it over HTTP, nothing in the client is mocked. It never
contacts DMarket and needs no real keys.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer
from nacl.signing import SigningKey
from tenacity import wait_none

from src.api.dmarket_api_client import DMarketAPIClient
from src.api.dmarket_api_client import core as client_core
from src.api.dmarket_api_client.rate_limiter import EndpointRateLimiter
from src.utils.clock_sync import clock_sync
from tests.contract.spec import request_errors

SECRET = "7" * 64
PUBLIC = SigningKey(bytes.fromhex(SECRET)).verify_key


@dataclass
class FakeDMarket:
    """Answers are queued per endpoint; the last one repeats."""

    url: str = ""
    answers: dict[tuple[str, str], list[Any]] = field(default_factory=dict)
    requests: list[tuple[str, str, dict[str, str], Any]] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)

    def answer(self, method: str, path: str, *payloads: Any) -> None:
        """payload: dict = 200 JSON; (status, payload) = error; ("hang",) = no answer; ("cut",) = half a body;
        ("unreadable",) = not HTTP; ("redirect", status, url) = the same path on another server."""
        self.answers[method, path] = list(payloads)

    def _check_auth(self, request: web.Request, raw: bytes) -> None:
        h = request.headers
        signature = h.get("X-Request-Sign", "")
        stamp = h.get("X-Sign-Date", "0")
        if h.get("X-Api-Key") != PUBLIC.encode().hex():
            self.problems.append("wrong X-Api-Key")
        if abs(time.time() - int(stamp)) > 120:
            self.problems.append(f"X-Sign-Date {stamp} is outside the 2-minute window")
        # DMarket signs the decoded path and the query as sent (README of dmarket/dm-trading-tools)
        _, mark, query = request.raw_path.partition("?")
        message = request.method.encode() + (request.path + mark + query).encode() + raw + stamp.encode()
        try:
            PUBLIC.verify(message, bytes.fromhex(signature.removeprefix("dmar ed25519 ")))
        except Exception as e:
            self.problems.append(f"bad signature for {request.method} {request.raw_path}: {e}")

    async def handle(self, request: web.Request) -> web.StreamResponse:
        raw = await request.read()
        body = json.loads(raw) if raw else None
        query = dict(request.query)
        self._check_auth(request, raw)
        self.problems += [
            f"{request.method} {request.path}: {e}"
            for e in request_errors(request.method, request.path, query, body)
        ]
        self.requests.append((request.method, request.path, query, body))
        queue = self.answers.get((request.method, request.path))
        if not queue:
            return web.json_response({"code": "NotFound"}, status=404)
        item = queue.pop(0) if len(queue) > 1 else queue[0]
        status, payload = item if isinstance(item, tuple) and len(item) == 2 else (200, item)
        if item == ("hang",):
            await asyncio.sleep(30)
        if item == ("unreadable",):
            assert request.transport is not None
            request.transport.write(b"HTTP/1.1 OK\r\n\r\n")  # the status code is missing
            request.transport.close()
        if isinstance(item, tuple) and item[0] == "redirect":
            return web.Response(status=item[1], headers={"Location": item[2] + request.path_qs})
        if item == ("cut",):
            response = web.StreamResponse(headers={"Content-Length": "100"})
            await response.prepare(request)
            await response.write(b'{"usd": ')
            assert request.transport is not None
            request.transport.close()
            return response
        if isinstance(payload, str):
            return web.Response(text=payload, status=status)
        return web.json_response(payload, status=status)


@pytest.fixture
async def dmarket() -> AsyncIterator[FakeDMarket]:
    fake = FakeDMarket()
    app = web.Application()
    app.router.add_route("*", "/{tail:.*}", fake.handle)
    server = TestServer(app)
    await server.start_server()
    fake.url = str(server.make_url("")).rstrip("/")
    yield fake
    await server.close()
    assert fake.problems == []


@pytest.fixture
async def elsewhere() -> AsyncIterator[tuple[str, list[web.Request]]]:
    """Another server: its address and the requests that reached it. It knows no DMarket path."""
    reached: list[web.Request] = []

    async def handle(request: web.Request) -> web.Response:
        reached.append(request)
        return web.json_response({"code": "NotFound"}, status=404)

    app = web.Application()
    app.router.add_route("*", "/{tail:.*}", handle)
    server = TestServer(app)
    await server.start_server()
    yield str(server.make_url("")).rstrip("/"), reached
    await server.close()


@pytest.fixture
async def client(dmarket: FakeDMarket, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[DMarketAPIClient]:
    """The real client pointed at the local server; DRY_RUN is off only for this server."""
    assert dmarket.url.startswith("http://127.0.0.1:")
    monkeypatch.setattr(client_core.Config, "DRY_RUN", False)
    monkeypatch.setattr(client_core, "rate_limiter", EndpointRateLimiter())
    monkeypatch.setattr(DMarketAPIClient, "RETRY_WAIT", wait_none())
    monkeypatch.setattr(DMarketAPIClient, "_cached_balance", None)

    async def synced(session: Any = None) -> bool:
        return True

    monkeypatch.setattr(clock_sync, "sync_with_dmarket", synced)
    monkeypatch.setattr(clock_sync, "_offset", 0.0)
    api = DMarketAPIClient(PUBLIC.encode().hex(), SECRET, base_url=dmarket.url)
    api._backoff_delay = api._backoff_min = api._backoff_max = 0.01
    yield api
    await api.close()
