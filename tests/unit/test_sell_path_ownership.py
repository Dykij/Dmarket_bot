"""The bot sells only what it bought, and reprices an offer instead of making a second one.

Real SQLite, fake API client (audit of 2026-12-17, ported 2026-12-23).
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.api.dmarket_api_client.exceptions import DMarketResponseError
from src.config import Config
from src.core.resale_pipeline import ResalePipeline
from src.core.target_sniping.core import SnipingLoop
from src.core.target_sniping.position_guard import _PositionGuardMixin
from src.core.target_sniping.resale_prod import _ResaleProdMixin
from src.db.price_history.core import PriceHistoryDB
from src.telegram.control_bot.commands import control

HOUR = 3600


@pytest.fixture
def db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[PriceHistoryDB]:
    monkeypatch.setattr(Config, "DRY_RUN", False)
    database = PriceHistoryDB(state_db=str(tmp_path / "state.db"), history_db=str(tmp_path / "history.db"))
    for module in (
        "db.price_history", "core.resale_pipeline", "core.target_sniping.resale",
        "core.target_sniping.resale_prod", "core.target_sniping.position_guard",
    ):
        monkeypatch.setattr(f"src.{module}.price_db", database)
    monkeypatch.setattr("src.core.target_sniping.resale_prod._record_confirmed_buy", AsyncMock())
    monkeypatch.setattr(
        "src.telegram.notifier.notifier",
        MagicMock(sell=AsyncMock(), listed=AsyncMock(), custom=AsyncMock()),
    )
    yield database
    database.close()


def _own(db: PriceHistoryDB, title: str, buy_price: float, asset_id: str = "", offer_id: str = "") -> int:
    db.add_virtual_item(title, buy_price, 0, False)
    row_id = int(db.execute_and_fetchone("SELECT MAX(id) AS id FROM virtual_inventory")["id"])
    if asset_id:
        db.attach_dm_item_id(row_id, asset_id)
    if offer_id:
        db.mark_listed(row_id, offer_id, 12.0)
    return row_id


def _row(db: PriceHistoryDB, row_id: int) -> dict[str, Any]:
    return dict(db.execute_and_fetchone("SELECT * FROM virtual_inventory WHERE id = ?", (row_id,)))


def _page(*ids: str, cursor: str | None = None) -> dict[str, Any]:
    return {"objects": [{"itemId": i, "title": "X", "inMarket": True} for i in ids], "cursor": cursor}


def _bot(*pages: Any) -> _ResaleProdMixin:
    bot = _ResaleProdMixin()
    bot.client = MagicMock(
        get_user_inventory=AsyncMock(side_effect=pages), batch_create_offers_v2=AsyncMock()
    )
    return bot


# 1. The owner's own copy


async def test_owner_copy_of_a_traded_title_gets_no_price_and_is_not_listed(db: PriceHistoryDB) -> None:
    """The average of past buys made the owner's copy look like a purchase of the bot."""
    _own(db, "X", 10.0, "a1", offer_id="o1")
    bot = _bot(_page("mine"))
    bot._current_agg_prices = {"X": {"best_bid": 50.0, "best_ask": 55.0}}

    assert await bot._sync_real_inventory("a8db") == 1
    mine = db.get_virtual_inventory("idle")
    assert [(r["dm_item_id"], r["buy_price"]) for r in mine] == [("mine", 0.0)]

    await bot._prod_list_unlocked(mine, "a8db")
    bot.client.batch_create_offers_v2.assert_not_called()


# 2. /sell


async def test_sell_command_skips_owner_copies_and_unlinked_rows(db: PriceHistoryDB) -> None:
    """Price 0 divided by zero; a row without an asset id took any copy with the same title."""
    _own(db, "X", 0.0, "mine")
    _own(db, "X", 10.0)
    linked = _own(db, "X", 10.0, "a3")
    client = MagicMock(
        get_aggregated_prices=AsyncMock(return_value={"X": {"best_bid": 15.0}}),
        get_user_inventory=AsyncMock(return_value={"objects": [{"assetId": "other", "title": "X"}]}),
        get_user_offers=AsyncMock(return_value={"objects": []}),
        batch_create_offers_v2=AsyncMock(return_value={"offers": [{"id": "o3", "assetId": "a3"}]}),
    )

    await ResalePipeline(client).sell_inventory_items()

    assert [r["asset_id"] for r in client.batch_create_offers_v2.call_args.args[0]] == ["a3"]
    assert _row(db, linked)["status"] == "listed"


# 3. Repricing


async def test_offer_with_unknown_cost_is_not_lowered(db: PriceHistoryDB) -> None:
    unknown, known = _own(db, "X", 0.0, "a1", "o1"), _own(db, "X", 5.0, "a2", "o2")
    db.state_conn.execute("UPDATE virtual_inventory SET listed_at = 1")
    db.state_conn.commit()
    bot = MagicMock(_current_agg_prices={})
    bot.client.batch_edit_offers_v2 = AsyncMock(return_value={"offers": [{"id": "o2", "assetId": "a2"}]})

    await SnipingLoop.reprice_unsold_offers(bot, "a8db")

    assert [e["offer_id"] for e in bot.client.batch_edit_offers_v2.call_args.args[0]] == ["o2"]
    assert (_row(db, unknown)["sell_price"], _row(db, known)["sell_price"]) == (12.0, 11.4)


# 4. Liquidation of items that are already on sale


def _guard(**client: Any) -> _PositionGuardMixin:
    guard = _PositionGuardMixin()
    guard.client = MagicMock(
        get_aggregated_prices=AsyncMock(return_value={t: {"best_bid": 8.0} for t in "ABCDX"}), **client
    )
    return guard


async def test_liquidation_reprices_items_already_on_sale(db: PriceHistoryDB) -> None:
    idle = _own(db, "A", 10.0, "a1")
    on_sale, refused, silent = (_own(db, t, 10.0, f"a{n}", f"o{n}") for t, n in (("B", 2), ("C", 3), ("D", 4)))
    guard = _guard(
        batch_create_offers_v2=AsyncMock(return_value={"offers": [{"id": "o1", "assetId": "a1"}]}),
        batch_edit_offers_v2=AsyncMock(
            return_value={"offers": [{"id": "o2", "assetId": "a2"}], "failed": [{"offerId": "o3", "code": "NotFound"}]}
        ),
    )

    result = await guard.emergency_liquidate_all("a8db")

    assert (result["liquidated"], result["errors"], result["total_value"], result["unknown"]) == (2, 1, 16.0, ["D"])
    assert [r["asset_id"] for r in guard.client.batch_create_offers_v2.call_args.args[0]] == ["a1"]
    edits = guard.client.batch_edit_offers_v2.call_args.args[0]
    assert [(e["offer_id"], e["new_price_usd"]) for e in edits] == [("o2", 8.0), ("o3", 8.0), ("o4", 8.0)]
    assert [_row(db, r)["sell_price"] for r in (idle, on_sale, refused, silent)] == [8.0, 8.0, 12.0, 12.0]


@pytest.mark.parametrize(
    ("error", "unknown"),
    [
        (TimeoutError(), ["X"]),
        (DMarketResponseError(MagicMock(), (), status=400), []),
    ],
)
async def test_failed_repricing_never_creates_a_second_offer(
    db: PriceHistoryDB, error: Exception, unknown: list[str]
) -> None:
    row = _own(db, "X", 10.0, "a1", "o1")
    guard = _guard(batch_create_offers_v2=AsyncMock(), batch_edit_offers_v2=AsyncMock(side_effect=error))

    result = await guard.emergency_liquidate_all("a8db")

    guard.client.batch_create_offers_v2.assert_not_called()
    assert (result["liquidated"], result["unknown"]) == (0, unknown)
    assert _row(db, row)["dm_offer_id"] == "o1"


async def test_repricing_sends_at_most_100_offers_per_request(db: PriceHistoryDB) -> None:
    for n in range(101):
        _own(db, "X", 10.0, f"a{n}", f"o{n}")

    async def confirm(edits: list[dict[str, Any]]) -> dict[str, Any]:
        return {"offers": [{"id": e["offer_id"], "assetId": e["asset_id"]} for e in edits]}

    guard = _guard(batch_edit_offers_v2=AsyncMock(side_effect=confirm))

    assert (await guard.emergency_liquidate_all("a8db"))["liquidated"] == 101
    assert [len(c.args[0]) for c in guard.client.batch_edit_offers_v2.call_args_list] == [100, 1]


async def test_liquidation_leaves_the_owners_items_alone(db: PriceHistoryDB) -> None:
    """An unknown buy price means the bot did not buy it, on sale or not (owner decision 2026-12-23)."""
    idle, listed = _own(db, "A", 0.0, "mine1"), _own(db, "B", 0.0, "mine2", "o2")
    bought = _own(db, "C", 10.0, "a3")
    guard = _guard(
        batch_create_offers_v2=AsyncMock(return_value={"offers": [{"id": "o3", "assetId": "a3"}]}),
        batch_edit_offers_v2=AsyncMock(),
    )

    result = await guard.emergency_liquidate_all("a8db")

    assert (result["liquidated"], result["errors"]) == (1, 0)
    assert [r["asset_id"] for r in guard.client.batch_create_offers_v2.call_args.args[0]] == ["a3"]
    guard.client.batch_edit_offers_v2.assert_not_called()
    assert [_row(db, r)["sell_price"] for r in (idle, listed, bought)] == [None, 12.0, 8.0]


@pytest.mark.parametrize("bought", [True, False])
async def test_liquidate_dialog_tells_about_the_owners_items(
    db: PriceHistoryDB, monkeypatch: pytest.MonkeyPatch, bought: bool
) -> None:
    _own(db, "Mine", 0.0, "mine")
    if bought:
        _own(db, "Bought", 10.0, "a1")
    monkeypatch.setattr(control.state, "client", object())
    message = MagicMock(answer=AsyncMock())

    await control.cmd_liquidate.__wrapped__(message)

    text = message.answer.call_args.args[0]
    assert "не продаются: 1" in text
    assert "`Mine`" not in text
    assert ("Обычные предметы: *1*" in text) == bought


async def test_liquidation_keeps_exclusive_items_unless_told_otherwise(db: PriceHistoryDB) -> None:
    ordinary, rare = _own(db, "A", 10.0, "a1"), _own(db, "B", 10.0, "a2")
    db.mark_exclusive(rare)
    guard = _guard(batch_create_offers_v2=AsyncMock(side_effect=[
        {"offers": [{"id": "o1", "assetId": "a1"}]}, {"offers": [{"id": "o2", "assetId": "a2"}]},
    ]))

    kept = await guard.emergency_liquidate_all("a8db")
    assert (kept["liquidated"], kept["skipped_exclusive"], kept["exclusive"]) == (1, 1, 0)
    assert [_row(db, r)["status"] for r in (ordinary, rare)] == ["listed", "idle"]

    db.update_virtual_status(ordinary, "sold")
    nothing_ordinary = await guard.emergency_liquidate_all("a8db")
    assert (nothing_ordinary["liquidated"], nothing_ordinary["skipped_exclusive"]) == (0, 1)

    sold = await guard.emergency_liquidate_all("a8db", include_exclusive=True)
    assert (sold["liquidated"], sold["skipped_exclusive"], sold["exclusive"]) == (1, 0, 1)
    assert _row(db, rare)["status"] == "listed"


@pytest.mark.parametrize(("ordinary", "rare", "contexts"), [
    (2, 0, ["yes:liquidate", "no:liquidate"]),
    (2, 1, ["yes:liquidate", "yes:liquidate_all", "no:liquidate"]),
    (0, 1, ["yes:liquidate_all", "no:liquidate"]),
])
async def test_liquidate_dialog_buttons(
    db: PriceHistoryDB, monkeypatch: pytest.MonkeyPatch, ordinary: int, rare: int, contexts: list[str]
) -> None:
    for n in range(ordinary + rare):
        row = _own(db, f"Item {n}", 10.0, f"a{n}")
        if n >= ordinary:
            db.mark_exclusive(row)
    monkeypatch.setattr(control.state, "client", object())
    message = MagicMock(answer=AsyncMock())

    await control.cmd_liquidate.__wrapped__(message)

    buttons = [b for line in message.answer.call_args.kwargs["reply_markup"].inline_keyboard for b in line]
    assert [b.callback_data.removeprefix("confirm:") for b in buttons] == contexts
    labels = " ".join(b.text for b in buttons)
    assert (f"обычные ({ordinary})" in labels) == (ordinary > 0)
    assert (f"включая ⭐ ({ordinary + rare})" in labels) == (rare > 0)


# 5. A buy without an answer


def _pending(db: PriceHistoryDB, age_hours: float) -> int:
    db.add_virtual_item("X", 7.5, status="pending")
    db.state_conn.execute("UPDATE virtual_inventory SET acquired_at = acquired_at - ?", (age_hours * HOUR,))
    db.state_conn.commit()
    return int(db.execute_and_fetchone("SELECT MAX(id) AS id FROM virtual_inventory")["id"])


@pytest.mark.parametrize(("age_hours", "status"), [(23, "pending"), (25, "failed")])
async def test_buy_that_never_arrived_is_closed_after_a_day(db: PriceHistoryDB, age_hours: int, status: str) -> None:
    row = _pending(db, age_hours)
    await _bot(_page())._sync_real_inventory("a8db")
    assert _row(db, row)["status"] == status


async def test_copy_that_comes_after_the_buy_was_closed_is_the_owners(db: PriceHistoryDB) -> None:
    _pending(db, 25)
    await _bot(_page())._sync_real_inventory("a8db")
    await _bot(_page("mine"))._sync_real_inventory("a8db")
    assert [(r["dm_item_id"], r["buy_price"]) for r in db.get_virtual_inventory("idle")] == [("mine", 0.0)]


async def test_buy_is_linked_after_the_bot_was_off_for_days(db: PriceHistoryDB) -> None:
    """The item came while the bot was off: it keeps its price instead of being closed."""
    row = _pending(db, 72)
    await _bot(_page("bought"))._sync_real_inventory("a8db")
    linked = _row(db, row)
    assert (linked["status"], linked["dm_item_id"], linked["buy_price"]) == ("idle", "bought", 7.5)


async def test_buy_is_not_closed_when_the_inventory_was_not_read_to_the_end(db: PriceHistoryDB) -> None:
    row = _pending(db, 72)
    _own(db, "Y", 1.0)
    full_page = {"objects": [{"itemId": f"y{n}", "title": "Y"} for n in range(50)], "cursor": "next"}
    await _bot(full_page, TimeoutError())._sync_real_inventory("a8db")
    assert _row(db, row)["status"] == "pending"


# 6. Findings of the review of 2026-12-23


async def test_simulated_buy_does_not_take_the_owners_copy(db: PriceHistoryDB) -> None:
    db.add_virtual_item("X", 10.0, 0, simulated=True)
    bot = _bot(_page("mine"))

    await bot._sync_real_inventory("a8db")

    rows = [(r["buy_price"], r["dm_item_id"]) for r in db.get_virtual_inventory("idle")]
    assert rows == [(10.0, None), (0.0, "mine")]


async def test_sale_of_the_owners_item_is_not_a_profit(db: PriceHistoryDB) -> None:
    """Its whole revenue was counted as a profit and lifted the daily loss limit."""
    mine = _own(db, "Knife", 0.0, "mine", offer_id="o9")
    bot = _bot()
    bot.risk = MagicMock()
    bot._dynamic_risk = MagicMock()
    sale = {"offerId": "o9", "price_usd": 100.0, "fee_usd": 10.0}
    bot.client.get_user_closed_offers = AsyncMock(
        side_effect=[{"objects": [sale | {"status": s}], "cursor": None} for s in ("trade_protected", "reverted")]
    )

    assert await bot._check_external_sales("a8db") == 1
    row = _row(db, mine)
    assert (row["status"], row["sell_price"], row["profit"]) == ("sold", 100.0, 0.0)

    assert await bot._check_external_sales("a8db") == 1  # and a reverted one takes nothing back
    assert _row(db, mine)["rollback_refund"] == 1
    assert bot.risk.mock_calls == bot._dynamic_risk.mock_calls == []


@pytest.mark.parametrize("pages, status", [
    # Kept open, the row would take the owner's Steam copy as its own when it is deposited
    ([{"objects": [{"itemId": "s1", "title": "X", "inMarket": False}], "cursor": None}], "failed"),
    ([{"objects": [{"itemId": "y", "title": "Y"}], "cursor": "2"}, _page("bought")], "idle"),
    ([{"objects": [{"itemId": "y", "title": "Y"}], "cursor": "2"}, _page()], "failed"),
    ([{"objects": [], "cursor": "2"}], "pending"),
    ([{}], "pending"),
])
async def test_buy_is_closed_only_when_its_item_is_nowhere(db: PriceHistoryDB, pages: list[Any], status: str) -> None:
    """A page with a cursor, short or empty, is not the last one."""
    db.add_virtual_item("X", 7.5, status="pending")
    db.state_conn.execute("UPDATE virtual_inventory SET acquired_at = acquired_at - ?", (25 * HOUR,))
    await _bot(*pages)._sync_real_inventory("a8db")
    assert _row(db, 1)["status"] == status


async def test_unlinked_rows_do_not_use_up_the_places_of_sell(db: PriceHistoryDB) -> None:
    for _ in range(10):
        _own(db, "X", 10.0)
    _own(db, "X", 10.0, "a11")
    api = MagicMock(
        get_aggregated_prices=AsyncMock(return_value={"X": {"best_bid": 15.0}}),
        batch_create_offers_v2=AsyncMock(return_value={"offers": [{"id": "o1", "assetId": "a11"}]}),
    )
    await ResalePipeline(api).sell_inventory_items()
    assert [p["asset_id"] for p in api.batch_create_offers_v2.await_args.args[0]] == ["a11"]
