"""Money accounting on the real sell/buy path: real SQLite, real SnipingLoop, only the API client is fake.

Each test pins a bug found by the 2026-12-16 audit of everything that decides prices and sales.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

# Imported before any fixture patches price_db: SnipingLoop() imports this module lazily,
# and a first import inside the patch window keeps the fixture DB after teardown.
import src.analytics.self_reflection  # noqa: F401
from src.config import Config
from src.core.resale_pipeline import ResalePipeline
from src.core.target_sniping.core import SnipingLoop
from src.db.price_history.core import PriceHistoryDB
from src.risk.dynamic_manager import DynamicRiskManager
from src.risk.liquidity_manager import LiquidityManager

PRICE_DB_USERS = (
    "src.db.price_history",
    "src.analytics.self_reflection",
    "src.core.resale_pipeline",
    "src.core.target_sniping.resale",
    "src.core.target_sniping.resale_dry",
    "src.core.target_sniping.resale_prod",
    "src.core.target_sniping.resale_pricing",
    "src.core.target_sniping.position_guard",
    "src.core.target_sniping.execution",
    "src.core.target_sniping.inventory",
)


@pytest.fixture
def db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[PriceHistoryDB]:
    monkeypatch.setenv("DMARKET_DATA_DIR", str(tmp_path))
    database = PriceHistoryDB()
    for module in PRICE_DB_USERS:
        monkeypatch.setattr(f"{module}.price_db", database)
    notifier = MagicMock(sell=AsyncMock(), buy=AsyncMock(), listed=AsyncMock())
    monkeypatch.setattr("src.telegram.notifier.notifier", notifier)
    yield database
    database.state_conn.close()
    database.history_conn.close()


@pytest.fixture
def loop(db: PriceHistoryDB) -> SnipingLoop:
    return SnipingLoop(MagicMock())


def _own(db: PriceHistoryDB, title: str, buy: float, asset_id: str) -> int:
    """Put an unlocked, already aged item into the inventory (older than STOP_LOSS_MIN_AGE_HOURS)."""
    db.add_virtual_item(title, buy, 0, False)
    row_id = int(db.execute_and_fetchone("SELECT MAX(id) AS id FROM virtual_inventory")["id"])
    db.attach_dm_item_id(row_id, asset_id)
    with db.state_conn:
        db.state_conn.execute("UPDATE virtual_inventory SET acquired_at = acquired_at - 864000")
    return row_id


def _row(db: PriceHistoryDB, row_id: int) -> dict[str, Any]:
    return dict(db.execute_and_fetchone("SELECT * FROM virtual_inventory WHERE id = ?", (row_id,)))


# --- simulation ---------------------------------------------------------------


async def test_item_sold_by_take_profit_is_not_listed_again(db, loop) -> None:
    row_id = _own(db, "TP", 10.0, "a1")
    loop._current_agg_prices = {"TP": {"best_bid": 20.0, "best_ask": 21.0}}

    await loop.auto_resale("a8db")

    row = _row(db, row_id)
    assert row["status"] == "sold"
    assert row["sell_price"] == 20.0
    assert row["profit"] == pytest.approx(8.0)  # 20 - 10% - 10


@pytest.mark.parametrize(
    ("best_bid", "expected_price"),
    [
        (11.4, None),  # below cost + margin + fee: wait, do not sell at a loss
        (11.9, 11.54),  # 3% under the best bid, the same price production would use
        (0.0, None),  # no market price: nothing to base a price on
    ],
)
async def test_simulated_listing_uses_the_market_price(db, loop, best_bid, expected_price) -> None:
    row_id = _own(db, "N", 10.0, "a1")
    loop._current_agg_prices = {"N": {"best_bid": best_bid, "best_ask": best_bid + 0.1}}

    await loop._dry_list_unlocked(db.get_virtual_inventory("idle"), "a8db")

    row = _row(db, row_id)
    assert row["status"] == ("idle" if expected_price is None else "listed")
    assert row["sell_price"] == expected_price
    if expected_price is not None:
        assert expected_price * 0.90 > 10.0


@pytest.mark.parametrize(
    ("best_bid", "best_ask", "offered"),
    [
        (5.0, 10.0, None),  # the ask did not move: a wide bid/ask gap is not a loss
        (5.0, 9.6, None),  # -4%: below the threshold
        (5.0, 9.49, 9.48),  # -5.1%: one cent under the ask, not the bid
        (5.0, 7.0, 9.45),  # crash: never below 10 * 0.85 / 0.9, i.e. a 15% loss after the fee
        (0.0, 9.0, 9.45),  # no buyers at all
    ],
)
async def test_stop_loss_compares_ask_with_ask_and_caps_the_loss(
    db, loop, best_bid, best_ask, offered
) -> None:
    row_id = _own(db, "SL", 10.0, "a1")
    loop._current_agg_prices = {"SL": {"best_bid": best_bid, "best_ask": best_ask}}

    assert await loop.check_stop_losses("a8db") == (0 if offered is None else 1)

    row = _row(db, row_id)
    assert row["status"] == ("idle" if offered is None else "listed")
    assert row["sell_price"] == offered
    if offered is not None:
        assert offered * 0.90 >= 10.0 * 0.85


async def test_stop_loss_sells_at_once_when_the_bid_is_above_the_limit(db, loop) -> None:
    row_id = _own(db, "SL", 10.0, "a1")
    loop._current_agg_prices = {"SL": {"best_bid": 9.47, "best_ask": 9.48}}

    assert await loop.check_stop_losses("a8db") == 1

    assert (_row(db, row_id)["status"], _row(db, row_id)["sell_price"]) == ("sold", 9.47)


@pytest.mark.parametrize(
    ("listed_at_price", "best_ask", "new_price"),
    [
        (11.0, 9.4, 10.45),  # stop-loss offer (the +1% floor is 11.22): goes down by 5%
        (9.5, 9.4, None),  # 9.03 would lose more than 15% after the fee
        (11.3, 9.4, None),  # ordinary offer: the +1% floor still holds
        (11.0, 10.0, None),  # the market did not fall (e.g. the fee went up): hold
    ],
)
async def test_reprice_lowers_a_stop_loss_offer_only_to_the_loss_limit(
    db, loop, monkeypatch, listed_at_price, best_ask, new_price
) -> None:
    monkeypatch.setattr(Config, "DRY_RUN", False)
    loop._current_agg_prices = {"SL": {"best_bid": 5.0, "best_ask": best_ask}}
    row_id = _own(db, "SL", 10.0, "a1")
    db.mark_listed(row_id, "offer-1", listed_at_price)
    with db.state_conn:
        db.state_conn.execute("UPDATE virtual_inventory SET listed_at = listed_at - 864000")
    loop.client.batch_edit_offers_v2 = AsyncMock(return_value={})

    await loop.reprice_unsold_offers("a8db")

    sent = [call.args[0][0]["new_price_usd"] for call in loop.client.batch_edit_offers_v2.await_args_list]
    assert sent == ([] if new_price is None else [new_price])


# --- production (fake client, no network) ---------------------------------------


async def test_sale_after_stop_loss_is_recorded(db, loop, monkeypatch) -> None:
    """The stop-loss offer must be tracked, else its loss never reaches the daily loss limit."""
    monkeypatch.setattr(Config, "DRY_RUN", False)
    row_id = _own(db, "SL", 10.0, "a1")
    loop._current_agg_prices = {"SL": {"best_bid": 8.0, "best_ask": 8.5}}
    loop.client.batch_create_offers_v2 = AsyncMock(
        return_value={"offers": [{"id": "offer-1", "assetId": "a1"}], "failed": []}
    )
    loop.client.get_user_closed_offers = AsyncMock(
        return_value={
            "objects": [
                {"offerId": "offer-1", "status": "successful", "price_usd": 8.0, "fee_usd": 0.4}
            ],
            "cursor": None,
        }
    )

    assert await loop.check_stop_losses("a8db") == 1
    assert _row(db, row_id)["dm_offer_id"] == "offer-1"
    assert await loop._check_external_sales("a8db") == 1

    assert _row(db, row_id)["status"] == "sold"
    assert _row(db, row_id)["profit"] == pytest.approx(-2.4)
    assert loop.risk.get_state().daily_realized_pnl == pytest.approx(-2.4)


async def test_sell_command_lists_each_copy_once_and_keeps_refused_ones(db, monkeypatch) -> None:
    monkeypatch.setattr(Config, "DRY_RUN", False)
    first, second, refused = _own(db, "X", 10.0, "a1"), _own(db, "X", 10.0, "a2"), _own(db, "Y", 10.0, "a3")
    client = MagicMock()
    client.get_aggregated_prices = AsyncMock(
        return_value={"X": {"best_bid": 15.0}, "Y": {"best_bid": 15.0}}
    )
    client.get_user_inventory = AsyncMock(
        return_value={"objects": [{"title": t, "itemId": a} for t, a in (("X", "a1"), ("X", "a2"), ("Y", "a3"))]}
    )
    client.get_user_offers = AsyncMock(return_value={"items": []})
    client.batch_create_offers_v2 = AsyncMock(
        return_value={
            "offers": [{"id": "o1", "assetId": "a1"}, {"id": "o2", "assetId": "a2"}],
            "failed": [{"assetId": "a3", "code": "InvalidArgument"}],
        }
    )

    listed = await ResalePipeline(client).sell_inventory_items()

    sent = [r["asset_id"] for r in client.batch_create_offers_v2.call_args.args[0]]
    assert sorted(sent) == ["a1", "a2", "a3"]
    assert len(listed) == 2
    assert {_row(db, first)["dm_offer_id"], _row(db, second)["dm_offer_id"]} == {"o1", "o2"}
    assert _row(db, refused)["status"] == "idle"


async def test_broken_inventory_page_does_not_turn_items_into_phantoms(db, loop, monkeypatch) -> None:
    """An item missing only because page 2 failed must stay in the inventory."""
    monkeypatch.setattr(Config, "DRY_RUN", False)
    from src.api.dmarket_api_client import DMarketAPIClient

    _own(db, "P1", 10.0, "a1")
    on_page_two = _own(db, "P2", 10.0, "a2")
    client = DMarketAPIClient("ab" * 32, "cd" * 32)
    page_one = {"items": [{"attributes": {"id": "a1", "title": "P1"}}], "cursor": "c2"}
    client.make_request = AsyncMock(side_effect=[page_one, RuntimeError("timeout")])  # type: ignore[method-assign]
    loop.client = client

    await loop._sync_inventory_statuses("a8db")

    assert _row(db, on_page_two)["status"] == "idle"


# --- limits -------------------------------------------------------------------


def _candidate(i: int, price: float) -> dict[str, Any]:
    return {
        "title": f"T{i}", "item_id": f"o{i}", "base_price": price, "list_price": price * 1.3,
        "buy_offer": {"offerId": f"o{i}", "price": {"amount": str(int(price * 100)), "currency": "USD"}},
    }


def _offers_at(price: float) -> AsyncMock:
    async def _answer(game_id: str, limit: int, title: str, **_filters) -> dict[str, Any]:
        del game_id, limit
        return {"items": [{"offerId": "o" + title[1:], "priceCents": str(int(price * 100)), "price": {"USD": str(int(price * 100))}}]}

    return AsyncMock(side_effect=_answer)


@pytest.mark.parametrize("dry_run", [True, False])
async def test_one_batch_cannot_exceed_the_daily_spend_limit(db, loop, monkeypatch, dry_run) -> None:
    """Every item alone fits the 15% daily limit ($15 of $100); five of them together do not."""
    monkeypatch.setattr(Config, "DRY_RUN", dry_run)
    loop.client.get_market_items_v2 = _offers_at(4.0)

    approved, _ = await loop._prepare_execution_batch(
        instant_buys=[_candidate(i, 4.0) for i in range(5)],
        current_balance=100.0, game_id="a8db", total_cash_usd=100.0,
    )

    assert sum(b["base_price"] for b in approved) == 12.0


async def test_spend_is_counted_even_when_the_limit_is_already_passed(db, loop) -> None:
    """Money already spent must be in the daily counter, otherwise the next cycle buys again."""
    loop.liquidity.daily_spend_log[loop.liquidity._get_today()] = 14.0
    item = _candidate(1, 4.0)

    left = await loop._record_execution_outcome(
        True, item, set(), "o1", "T1", 4.0, "", False, "a8db", 100.0, 5.0
    )

    assert loop.liquidity.get_today_spend() == 18.0
    assert left == 96.0


def test_pending_spend_counts_towards_the_daily_limit() -> None:
    manager = LiquidityManager()
    manager._db_loaded = True
    assert manager.can_spend(4.0, "a8db", 100.0, pending=11.0)
    assert not manager.can_spend(4.0, "a8db", 100.0, pending=11.01)


async def test_profitable_history_does_not_block_buying(db, loop, monkeypatch) -> None:
    """Kelly is a share of the whole account, not of the item price."""
    monkeypatch.setattr(loop, "_simulate_competition", lambda margin: True)
    loop._dynamic_risk = DynamicRiskManager()
    for _ in range(6):
        loop._dynamic_risk.record_trade(True, 3.0)
    for _ in range(4):
        loop._dynamic_risk.record_trade(False, 0.0, 1.0)
    loop._batch_equity_usd = 100.0

    bought = await loop._simulate_dry_run_execution(
        _candidate(1, 5.0), "T1", 5.0, 6.5, "o1", False, 0.3, "a8db", 95.0, ""
    )

    assert bought
    assert [r["hash_name"] for r in db.get_virtual_inventory("idle", False)] == ["T1"]
    assert _row(db, 1)["simulated"] == 1  # never linked to an item of the account


# --- trade history --------------------------------------------------------------


async def test_production_buy_and_sale_form_one_trade_and_warm_up_kelly(
    db, loop, monkeypatch, tmp_path
) -> None:
    from src.db.profit_tracker import ProfitTrackerDB

    trades = ProfitTrackerDB(str(tmp_path / "trades.db"))
    monkeypatch.setattr("src.db.profit_tracker.db", trades)
    monkeypatch.setattr(Config, "DRY_RUN", False)

    await loop._record_execution_outcome(
        False, _candidate(1, 10.0), {"o1"}, "o1", "T1", 10.0, "", False, "a8db", 100.0, 13.0
    )
    trades.record_sell("T1", 13.0)

    (trade,) = trades.get_recent_trades(days=30)  # every title, as the Kelly warm-up asks
    assert trade["net_profit"] == pytest.approx(2.35)
    assert trades.get_recent_trades("other") == []
    trades.close()


@pytest.mark.parametrize(("asset_id_in_answer", "expected_asset"), [("", ""), ("a9", "a9")])
async def test_production_buy_keeps_its_price(db, loop, monkeypatch, asset_id_in_answer, expected_asset) -> None:
    """A bought item must be stored with its cost, whether or not the answer names the asset."""
    monkeypatch.setattr(Config, "DRY_RUN", False)
    await loop._record_execution_outcome(
        False, _candidate(1, 10.0), {"o1"}, "o1", "T1", 10.0, asset_id_in_answer, False, "a8db", 100.0, 13.0
    )
    (row,) = db.get_virtual_inventory("idle", False)
    assert row["buy_price"] == 10.0
    assert (row["dm_item_id"] or "") == expected_asset
