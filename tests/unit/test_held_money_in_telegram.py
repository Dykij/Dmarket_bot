"""Held sale money outside of `usd`: what Telegram shows as available and as the equity."""

from __future__ import annotations

import json
import time
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock

import pytest

from src.api.dmarket_api_client import DMarketAPIClient
from src.config import Config
from src.core import held_money
from src.core.target_sniping import scheduler
from src.db.price_history.core import PriceHistoryDB
from src.telegram.control_bot import resilience


@pytest.fixture
def account(tmp_path, monkeypatch):
    """usd 40.00, $3.60 of a sale on hold (Frozen), $3.24 held by DMarket."""
    db = PriceHistoryDB(state_db=str(tmp_path / "s.db"), history_db=str(tmp_path / "h.db"))
    db.add_virtual_item("Sold", 3.0, 0)
    db.record_virtual_sale(1, 3.6, 0.36)
    db.set_funds_hold(1, time.time() + 86400)
    for module in ("src.db.price_history", "src.core.held_money", "src.core.cash"):
        monkeypatch.setattr(f"{module}.price_db", db)
    monkeypatch.setattr(Config, "DRY_RUN", False)
    monkeypatch.setattr(DMarketAPIClient, "_cached_balance", None)
    monkeypatch.setattr(DMarketAPIClient, "_cached_balance_ts", time.monotonic())
    client = DMarketAPIClient("ab" * 32, "cd" * 32)
    client.make_request = AsyncMock(return_value={"usd": "4000", "usdTradeProtected": "324"})

    @asynccontextmanager
    async def connect():
        yield client

    monkeypatch.setattr(resilience, "dmarket_client", connect)
    client.db = db
    yield client
    db.close()


def _save(client, verdict: str, held: float = 5.0) -> None:
    client.db.save_state("held_money", json.dumps({"verdict": verdict, "base": 43.0, "held": held, "announced": verdict}))


@pytest.mark.parametrize(("verdict", "cached", "dry_run", "available", "total"), [
    ("outside", False, False, 40.0, 43.24),
    ("outside", True, False, 40.0, 45.0),
    ("inside", False, False, 36.4, 40.0),
    ("", False, False, 36.4, 40.0),
    ("outside", False, True, 36.4, 40.0),
])
async def test_equity_in_telegram(account, monkeypatch, verdict, cached, dry_run, available, total) -> None:
    _save(account, verdict)
    if cached:
        monkeypatch.setattr(DMarketAPIClient, "_cached_balance", 40.0)
        account.make_request.side_effect = TimeoutError("down")
    if dry_run:
        monkeypatch.setattr(Config, "DRY_RUN", True)
        monkeypatch.setattr(account.db, "get_simulated_cash_delta", lambda: 0.0)
    balance, equity = await resilience.fetch_equity()
    assert balance == 40.0
    assert (equity["available"], equity["total"]) == (pytest.approx(available), pytest.approx(total))
    assert (equity["cash"], equity["frozen"]) == (40.0, 3.6)
    shown = await resilience.fetch_balance_data()
    assert (shown["avail_str"], shown["frozen_str"], shown["total_str"]) == (f"${available:.2f}", "$3.60", f"${total:.2f}")


async def test_equity_of_the_daily_report(account) -> None:
    _save(account, "outside")
    cash = await account.get_real_balance()
    assert (await held_money.account_equity(account, cash))["total"] == pytest.approx(43.24)


async def test_nothing_saved_yet(account) -> None:
    assert (await held_money.account_equity(account, 40.0))["total"] == 40.0


async def test_the_loop_gives_this_equity_to_the_daily_report(account, monkeypatch) -> None:
    _save(account, "outside")
    given: dict = {}

    class _Stop(BaseException):
        pass

    def report(**kwargs):
        given.update(kwargs)
        raise _Stop

    monkeypatch.setattr(scheduler, "DailyBriefingScheduler", report)
    loop = scheduler._SchedulerMixin()
    loop.client, loop.risk, loop.target_games = account, None, []
    monkeypatch.setattr(loop, "_run_maintenance_loop", AsyncMock(), raising=False)
    monkeypatch.setattr(loop, "_run_cycle_watch", AsyncMock(), raising=False)
    with pytest.raises(BaseException):  # noqa: B017, PT011  (the group wraps _Stop)
        await loop.start()
    equity = await given["get_equity"](await given["get_balance"]())
    assert equity["total"] == pytest.approx(43.24)
