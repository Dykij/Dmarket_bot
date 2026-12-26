"""A failed inventory check is visible: one warning per row of failures, one message when it works again.

Real SQLite in a temp folder; the DMarket client is fake, or real with a fake make_request.
"""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.api.dmarket_api_client import DMarketAPIClient
from src.config import Config
from src.core.target_sniping.inventory import _InventoryMixin
from src.db.price_history.core import PriceHistoryDB

ITEMS = [{"itemId": "a1", "title": "X", "status": "active", "FinalizationTime": 0.0}]
SECRET = "X-Api-Key: 0123abcd"


class _Bot(_InventoryMixin):
    def __init__(self, answers: list[Any]) -> None:
        self.client = SimpleNamespace(get_user_inventory_detailed=AsyncMock(side_effect=answers))
        self.risk = MagicMock()


@pytest.fixture
def db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[PriceHistoryDB]:
    monkeypatch.setenv("DMARKET_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(Config, "DRY_RUN", False)
    database = PriceHistoryDB()
    monkeypatch.setattr("src.core.target_sniping.inventory.price_db", database)
    yield database
    database.close()


async def _messages(bot: _Bot, cycles: int, caplog: pytest.LogCaptureFixture) -> list[list[tuple[str, str]]]:
    """What the log shows after each cycle at the working level (INFO)."""
    seen = []
    with caplog.at_level(logging.INFO, logger="SnipingBot"):
        for _ in range(cycles):
            caplog.clear()
            await bot._sync_inventory_statuses("a8db")
            seen.append([(r.levelname, r.getMessage()) for r in caplog.records if "[STATUS-SYNC] inventory" in r.getMessage()])
    return seen


async def test_one_warning_per_series_and_one_recovery_message(db, caplog) -> None:
    del db
    failure = RuntimeError(f"response body, {SECRET}")
    bot = _Bot([ITEMS, failure, KeyError(SECRET), failure, ITEMS, ITEMS, failure])

    cycles = await _messages(bot, 7, caplog)

    assert [[level for level, _ in c] for c in cycles] == [[], ["WARNING"], [], [], ["INFO"], [], ["WARNING"]]
    assert "RuntimeError" in cycles[1][0][1]
    assert SECRET not in str(cycles)


async def test_failed_dmarket_request_is_a_series_too(db, caplog) -> None:
    """The real client catches a request error and returns None instead of raising."""
    del db
    client = DMarketAPIClient("ab" * 32, "cd" * 32)
    page = {"items": [{"attributes": {"id": "a1", "title": "X"}}], "cursor": ""}
    client.make_request = AsyncMock(side_effect=[RuntimeError("500"), RuntimeError("500"), page, page])  # type: ignore[method-assign]
    bot = _Bot([])
    bot.client = client

    cycles = await _messages(bot, 4, caplog)

    assert [[level for level, _ in c] for c in cycles] == [["WARNING"], [], ["INFO"], []]


async def test_unread_inventory_does_not_end_the_series(db, caplog) -> None:
    """None and a single empty answer compare nothing, so they are not a recovery."""
    del db
    failure = RuntimeError("x")
    bot = _Bot([failure, None, [], failure, ITEMS])

    cycles = await _messages(bot, 5, caplog)

    assert [[level for level, _ in c] for c in cycles] == [["WARNING"], [], [], [], ["INFO"]]


async def test_database_failure_is_reported_too(db, caplog, monkeypatch) -> None:
    monkeypatch.setattr(db, "get_virtual_inventory", MagicMock(side_effect=sqlite3.OperationalError("disk I/O error")))

    cycles = await _messages(_Bot([ITEMS]), 1, caplog)

    assert [level for level, _ in cycles[0]] == ["WARNING"]
    assert "OperationalError" in cycles[0][0][1]


async def test_no_log_level_shows_the_error_text(db, caplog) -> None:
    del db
    bot = _Bot([RuntimeError(SECRET), RuntimeError(SECRET)])

    with caplog.at_level(logging.DEBUG, logger="SnipingBot"):
        await bot._sync_inventory_statuses("a8db")
        await bot._sync_inventory_statuses("a8db")

    assert SECRET not in caplog.text
