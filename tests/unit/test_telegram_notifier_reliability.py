"""Telegram notifier reliability: a network drop or 5xx must not lose an alert, and 429 must not trip the breaker."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import aiohttp

from src.telegram.notifier import _TelegramNotifier


class _Answer:
    def __init__(self, status: int, body: dict[str, Any]) -> None:
        self.status = status
        self._body = json.dumps(body)

    async def text(self) -> str:
        return self._body

    async def __aenter__(self) -> _Answer:
        return self

    async def __aexit__(self, *_: object) -> None:
        return None


class _Session:
    """Answers in order; an Exception in the list is raised as a transport error."""

    closed = False

    def __init__(self, *answers: Any) -> None:
        self.answers = list(answers)
        self.texts: list[str] = []

    def post(self, _url: str, json: dict[str, Any]) -> Any:
        self.texts.append(json["text"])
        answer = self.answers.pop(0) if self.answers else (200, {"ok": True})
        if isinstance(answer, BaseException):
            raise answer
        status, body = answer
        return _Answer(status, body)

    async def close(self) -> None:
        self.closed = True


def _notifier(session: _Session) -> _TelegramNotifier:
    n = _TelegramNotifier()
    n._token, n._chat_id, n._enabled = "1:t", "1", True
    n.THROTTLE_S = dict.fromkeys(n.THROTTLE_S, 0.01)
    n.TRANSIENT_RETRY_S = 0.05
    n._session = session  # type: ignore[assignment]
    return n


async def _drain(n: _TelegramNotifier) -> None:
    await asyncio.wait_for(asyncio.gather(*n._flush_tasks.values()), timeout=3)


async def test_network_drop_does_not_lose_the_alert() -> None:
    session = _Session(aiohttp.ClientConnectionError("reset"), (200, {"ok": True}))
    n = _notifier(session)
    await n.custom("circuit breaker tripped")
    await _drain(n)
    assert session.texts == ["circuit breaker tripped", "circuit breaker tripped"]
    assert n.stats()["pending"] == 0


async def test_5xx_does_not_lose_the_alert() -> None:
    session = _Session((502, {"ok": False}), (200, {"ok": True}))
    n = _notifier(session)
    await n.custom("daily loss limit")
    await _drain(n)
    assert session.texts == ["daily loss limit", "daily loss limit"]
    assert n.stats()["pending"] == 0


async def test_client_error_4xx_is_not_retried_forever() -> None:
    """A permanent refusal (chat not found) is dropped once, not queued again."""
    session = _Session((400, {"ok": False, "description": "Bad Request: chat not found"}))
    n = _notifier(session)
    await n.custom("hello")
    await asyncio.sleep(0.1)
    assert session.texts == ["hello"]
    assert n.stats()["pending"] == 0


async def test_rate_limit_answers_do_not_open_the_circuit_breaker() -> None:
    """Telegram's 429 says when to retry; it is not a fault, so it must not block critical alerts."""
    too_many = (429, {"ok": False, "parameters": {"retry_after": 0}})
    session = _Session(*([too_many] * 5), (200, {"ok": True}))
    n = _notifier(session)
    n.TRANSIENT_RETRY_S = 0.01
    await n.custom("first", severity="critical")
    await asyncio.sleep(0.2)
    assert n._cb_is_open() is False
    assert n.stats()["circuit_breaker"]["consecutive_failures"] == 0


async def test_alert_during_an_open_breaker_is_delivered_after_it_closes() -> None:
    session = _Session()
    n = _notifier(session)
    n.CB_COOLDOWN_S = 0.05
    n.cb_force_open()
    await n.crash("daily loss limit")
    assert session.texts == []
    await _drain(n)
    assert "daily loss limit" in session.texts[0]


async def test_long_outage_keeps_every_alert_in_order() -> None:
    session = _Session(*[aiohttp.ClientConnectionError("down")] * 7)
    n = _notifier(session)
    n.TRANSIENT_RETRY_S = n.CB_COOLDOWN_S = 0.01
    for name in ("one", "two", "three"):
        await n.custom(name)
    await _drain(n)
    assert [t for t in "\n\n".join(session.texts[7:]).split("\n\n")] == ["one", "two", "three"]


async def test_a_bug_in_the_code_is_not_retried() -> None:
    session = _Session(TypeError("not JSON serializable"))
    n = _notifier(session)
    await n.custom("x")
    await asyncio.sleep(0.1)
    assert session.texts == ["x"]
