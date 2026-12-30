"""Reverted sales, buys without an answer, items that come back: real SQLite, stubbed client."""

from __future__ import annotations

import asyncio
import time
from unittest.mock import AsyncMock, MagicMock

import aiohttp

import pytest
from tenacity import Future, RetryError

from src.api.dmarket_api_client.exceptions import DMarketResponseError
from src.config import Config
from src.core.target_sniping import execution, resale_prod
from src.core.target_sniping.execution import _ExecutionMixin
from src.core.target_sniping.resale_prod import _ResaleProdMixin
from src.db import profit_tracker
from src.db.price_history.core import PriceHistoryDB
from src.db.profit_tracker import ProfitTrackerDB

TITLE = "AK-47 | Redline (Field-Tested)"
ITEM = "3d9c9c6a-4f2e-4b83-a1c7-90ab12cd34e1"


class _Bot(_ExecutionMixin, _ResaleProdMixin):
    def __init__(self, sent: list[dict]) -> None:
        self.client = MagicMock()
        self.liquidity = MagicMock()
        self.risk = MagicMock()
        self._dynamic_risk = MagicMock()
        self._permanent_failures = set()
        self._failed_offer_ids = {}
        self._failure_counts = {}
        self._background_tasks = set()
        self._prepare_execution_batch = AsyncMock(return_value=(sent, 100.0))
        self._simulate_network_latency = AsyncMock()
        self._maybe_inject_error = MagicMock()

    def inventory(self, *ids: str) -> None:
        objects = [{"itemId": i, "title": TITLE, "inMarket": True} for i in ids]
        self.client.get_user_inventory = AsyncMock(return_value={"objects": objects, "cursor": None})

    def closed(self, status: str, fin: float = 0.0) -> None:
        offer = {"offerId": "off-1", "status": status, "price_usd": 16.0, "fee_usd": 1.6, "finalization_time": fin}
        self.client.get_user_closed_offers = AsyncMock(return_value={"objects": [offer], "cursor": None})


@pytest.fixture
def db(tmp_path, monkeypatch):
    inst = PriceHistoryDB(state_db=str(tmp_path / "state.db"), history_db=str(tmp_path / "history.db"))
    notifier = MagicMock(custom=AsyncMock(), sell=AsyncMock(), buy=AsyncMock())
    for module in (execution, resale_prod):
        monkeypatch.setattr(module, "price_db", inst)
        monkeypatch.setattr(module, "_get_notifier", lambda: notifier)
    inst.notifier = notifier
    yield inst
    inst.close()


@pytest.fixture
def trades(tmp_path, monkeypatch):
    inst = ProfitTrackerDB(str(tmp_path / "trades.db"))
    monkeypatch.setattr(profit_tracker, "db", inst)
    yield inst
    inst.close()


def _rows(db) -> list[dict]:
    return [dict(r) for r in db.state_conn.execute("SELECT * FROM virtual_inventory ORDER BY id")]


def _listed(db, trades) -> None:
    db.add_virtual_item(TITLE, 10.0)
    db.attach_dm_item_id(1, ITEM)
    db.mark_listed(1, "off-1", 16.0)
    trades.record_buy(TITLE, 10.0)


async def test_sale_reverted_after_trade_protection_is_taken_back(db, trades) -> None:
    _listed(db, trades)
    bot = _Bot([])
    bot.closed("trade_protected", time.time() + 5 * 86400)
    assert await bot._check_external_sales("a8db") == 1
    assert _rows(db)[0]["profit"] == pytest.approx(4.4)
    assert db.get_frozen_funds() == 16.0

    bot.closed("reverted")
    assert await bot._check_external_sales("a8db") == 1
    row = _rows(db)[0]
    assert (row["profit"], row["sell_price"], row["rollback_refund"]) == (0, 0, 1)
    assert db.get_frozen_funds() == 0
    assert trades.get_recent_trades(days=30) == []
    assert bot.risk.record_trade_outcome.call_args.kwargs["pnl_usd"] == pytest.approx(-4.4)
    await asyncio.sleep(0)
    db.notifier.custom.assert_awaited_once()
    assert await bot._check_external_sales("a8db") == 0  # taken back once only


async def test_sale_that_ends_well_is_counted_once(db, trades) -> None:
    _listed(db, trades)
    bot = _Bot([])
    bot.closed("trade_protected", time.time() + 86400)
    await bot._check_external_sales("a8db")
    bot.closed("successful")
    assert await bot._check_external_sales("a8db") == 0
    assert len(trades.get_recent_trades(days=30)) == 1


async def test_early_revert_has_no_revenue_and_the_item_can_return(db, trades) -> None:
    _listed(db, trades)
    bot = _Bot([])
    bot.closed("reverted")
    await bot._check_external_sales("a8db")
    row = _rows(db)[0]
    assert (row["status"], row["sell_price"], row["profit"]) == ("sold", 0, 0)
    bot.risk.record_trade_outcome.assert_not_called()

    bot.inventory(ITEM)
    assert await bot._sync_real_inventory("a8db") == 1
    row = _rows(db)[0]
    assert (row["status"], row["buy_price"], row["rollback_refund"], row["dm_offer_id"]) == ("idle", 10.0, 0, None)


async def test_phantom_item_seen_again_is_sellable(db) -> None:
    db.add_virtual_item(TITLE, 10.0)
    db.attach_dm_item_id(1, ITEM)
    db.update_virtual_status(1, "phantom")
    bot = _Bot([])
    bot.inventory(ITEM)
    await bot._sync_real_inventory("a8db")
    assert [(r["status"], r["buy_price"]) for r in _rows(db)] == [("idle", 10.0)]


def _http(status: int) -> aiohttp.ClientResponseError:
    """An answer aiohttp could not read: a plain ClientResponseError, so the outcome is unknown."""
    return aiohttp.ClientResponseError(MagicMock(), (), status=status)


def _dm(status: int) -> DMarketResponseError:
    """A readable DMarket refusal (the body was parsed): a definite rejection."""
    return DMarketResponseError(MagicMock(), (), status=status, dm_code="InvalidOffer")


def _candidate() -> dict:
    return {
        "title": TITLE, "item_id": "off-9", "base_price": 7.5, "list_price": 9.0,
        "buy_offer": {"offerId": "off-9"},
    }


async def _buy(bot: _Bot, error: Exception, monkeypatch) -> None:
    monkeypatch.setattr(Config, "DRY_RUN", False)
    bot.client.buy_items = AsyncMock(side_effect=error)
    with pytest.raises(type(error)):
        await bot._execute_instant_buys(instant_buys=[_candidate()], current_balance=100.0, game_id="a8db")


@pytest.mark.parametrize("error", [TimeoutError(), aiohttp.ServerDisconnectedError(), _http(502)])
async def test_price_survives_a_lost_buy_answer(db, trades, monkeypatch, error) -> None:
    bot = _Bot([_candidate()])
    await _buy(bot, error, monkeypatch)
    assert [(r["status"], r["buy_price"]) for r in _rows(db)] == [("pending", 7.5)]
    assert db.get_total_equity(0.0)["assets"] == 0  # not an asset until it is seen
    bot.liquidity.record_spend.assert_called_once_with(7.5)
    assert bot._permanent_failures == {"off-9"}

    bot.inventory(ITEM)
    await bot._sync_real_inventory("a8db")
    assert [(r["status"], r["buy_price"], r["dm_item_id"]) for r in _rows(db)] == [("idle", 7.5, ITEM)]
    assert trades.conn.execute("SELECT buy_price FROM open_positions").fetchone()[0] == 7.5


@pytest.mark.parametrize("error", [_dm(400), _http(429), RetryError(Future(3))])
async def test_refused_buy_leaves_no_row(db, monkeypatch, error) -> None:
    bot = _Bot([_candidate()])
    await _buy(bot, error, monkeypatch)
    assert _rows(db) == []
    bot.liquidity.record_spend.assert_not_called()


async def test_started_buy_that_never_arrived_is_closed_after_the_lock(db, trades, monkeypatch) -> None:
    """TxPending is not final (spec v2.0.0): the offer started, the item never came."""
    monkeypatch.setattr(Config, "DRY_RUN", False)
    bot = _Bot([_candidate()])
    bot.client.buy_items = AsyncMock(
        return_value={"status": "TxPending", "orderId": "o", "txId": "t", "dmOffersStatus": {"off-9": {"started": True}}}
    )
    await bot._execute_instant_buys(instant_buys=[_candidate()], current_balance=100.0, game_id="a8db")
    await asyncio.sleep(0)
    bot.inventory()
    db.notifier.custom.reset_mock()

    await bot._sync_real_inventory("a8db")  # protected items may still be on their way
    assert _rows(db)[0]["status"] == "idle"
    assert db.get_total_equity(100.0)["total"] == 107.5

    ends = time.time() - (Config.TRADE_LOCK_HOURS + 25) * 3600
    db.state_conn.execute("UPDATE virtual_inventory SET acquired_at = ?, unlock_at = ?", (ends, time.time() - 25 * 3600))
    bot.client.get_user_inventory = AsyncMock(side_effect=OSError("network"))
    await bot._sync_real_inventory("a8db")  # the inventory was not read: no conclusion
    assert _rows(db)[0]["status"] == "idle"

    bot.inventory()
    await bot._sync_real_inventory("a8db")
    await asyncio.sleep(0)
    assert _rows(db)[0]["status"] == "failed"
    assert db.get_total_equity(100.0)["total"] == 100.0
    db.notifier.custom.assert_awaited_once()

    # The price of the lost buy ($7.50) must not become the cost of the next copy
    trades.record_buy(TITLE, 10.0)
    assert trades.record_sell(TITLE, 9.0, 0.0)["net_profit"] == -1.0


async def test_delivered_and_simulated_buys_are_not_closed(db) -> None:
    for _ in range(3):
        db.add_virtual_item(TITLE, 10.0, 0)
    db.attach_dm_item_id(1, ITEM)
    db.state_conn.execute("UPDATE virtual_inventory SET unlock_at = 1, simulated = 0")
    db.state_conn.execute("UPDATE virtual_inventory SET simulated = 1 WHERE id = 2")
    bot = _Bot([])
    bot.inventory(ITEM, "arrived-now")
    await bot._sync_real_inventory("a8db")
    assert [r["status"] for r in _rows(db)] == ["idle", "idle", "idle"]
