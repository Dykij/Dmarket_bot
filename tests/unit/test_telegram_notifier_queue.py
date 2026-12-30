"""Held-back Telegram messages are delivered later instead of being lost."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.core import daily_briefing
from src.telegram.notifier import _TelegramNotifier

# https://core.telegram.org/bots/api#making-requests + #responseparameters
TOO_MANY = {
    "ok": False,
    "error_code": 429,
    "description": "Too Many Requests: retry after 1",
    "parameters": {"retry_after": 0.05},
}


class _Session:
    """aiohttp session double: answers with the given statuses, then always 200."""

    closed = False

    def __init__(self, *answers: tuple[int, dict[str, Any]]) -> None:
        self.answers = list(answers)
        self.texts: list[str] = []
        self.times: list[float] = []

    def post(self, _url: str, json: dict[str, Any]) -> Any:
        self.texts.append(json["text"])
        self.times.append(asyncio.get_running_loop().time())
        status, body = self.answers.pop(0) if self.answers else (200, {"ok": True})
        return _Answer(status, body)

    async def close(self) -> None:
        self.closed = True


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


def _notifier(session: _Session, window: float = 0.05) -> _TelegramNotifier:
    n = _TelegramNotifier()
    n._token, n._chat_id, n._enabled = "1:t", "1", True
    n.THROTTLE_S = dict.fromkeys(n.THROTTLE_S, window)
    n._session = session  # type: ignore[assignment]
    return n


async def _drain(n: _TelegramNotifier) -> None:
    await asyncio.wait_for(asyncio.gather(*n._flush_tasks.values()), timeout=3)


async def test_messages_inside_the_window_arrive_together_in_order() -> None:
    session = _Session()
    n = _notifier(session)
    for title in ("A", "B", "C"):
        await n.buy(title, 1.0, 2.0)
    await _drain(n)
    assert len(session.texts) == 2  # A at once; B and C in one message after the window
    assert session.texts[1].index("<code>B</code>") < session.texts[1].index("<code>C</code>")
    assert session.times[1] - session.times[0] >= 0.045


async def test_batch_is_split_between_messages_not_inside_one() -> None:
    session = _Session()
    n = _notifier(session)
    texts = ["first", "x" * 3000, "y" * 3000]
    for text in texts:
        await n.custom(text)
    await _drain(n)
    assert session.texts == texts


async def test_429_waits_retry_after_and_resends_first() -> None:
    body = {**TOO_MANY, "parameters": {"retry_after": 0.2}}
    session = _Session((429, body))
    n = _notifier(session, window=0.01)
    assert await n.custom("one") is False
    await n.custom("two", severity="critical")  # the pause is for the whole chat
    await _drain(n)
    assert session.texts[0] == "one"
    assert sorted(session.texts[1:]) == ["one", "two"]
    assert session.times[1] - session.times[0] >= 0.19


async def test_full_queue_drops_the_oldest_and_counts_it() -> None:
    session = _Session()
    n = _notifier(session)
    n.MAX_PENDING = 2
    for text in ("sent", "lost", "kept 1", "kept 2"):
        await n.custom(text)
    await _drain(n)
    assert session.texts == ["sent", "kept 1\n\nkept 2"]
    assert n.stats()["total_dropped"] == 1
    assert n.stats()["pending"] == 0


async def test_close_cancels_the_waiting_task() -> None:
    n = _notifier(_Session(), window=60)
    await n.custom("one")
    await n.custom("two")
    task = n._flush_tasks["info"]
    await n.close()
    await asyncio.gather(task, return_exceptions=True)
    assert task.cancelled()


async def test_listing_is_not_announced_as_a_purchase() -> None:
    session = _Session()
    await _notifier(session).listed("AK-47 | Redline", 10.0, 11.5)
    assert "ВЫСТАВЛЕНО" in session.texts[0]
    assert "КУПЛЕНО" not in session.texts[0]
    assert "$10.00" in session.texts[0] and "$11.50" in session.texts[0]


@pytest.mark.parametrize("now", [
    datetime(2026, 12, 31, 12, tzinfo=timezone.utc),
    datetime(2027, 2, 28, 12, tzinfo=timezone.utc),
    datetime(2026, 12, 17, 12, tzinfo=timezone.utc),
])
async def test_briefing_is_scheduled_across_the_end_of_a_month(monkeypatch, now: datetime) -> None:
    scheduler = daily_briefing.DailyBriefingScheduler(MagicMock(), AsyncMock())
    scheduler._stop_event = asyncio.Event()
    scheduler._startup_sent = True
    monkeypatch.setattr(daily_briefing, "datetime", MagicMock(now=lambda _tz: now))
    waits: list[float] = []

    async def stop_waiting(coro: Any, timeout: float) -> None:
        coro.close()
        waits.append(timeout)

    monkeypatch.setattr(daily_briefing.asyncio, "wait_for", stop_waiting)
    await scheduler._run()
    assert waits == [12 * 3600]
