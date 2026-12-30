"""Profit shown to the owner (/profits, /daily, /analyze), every number computed by hand.

Sold: 10 -> 12 minus 0.24 = +1.76; 10 -> 11 minus 1.10 = -0.10; the owner's own item for 50;
one sale that DMarket reverted. So the bot made 2 trades, won 1 and earned 1.66.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from src.analytics import self_reflection as reflection_mod
from src.config import Config
from src.db.price_history.core import PriceHistoryDB
from src.telegram.control_bot import formatters
from src.telegram.control_bot.commands import views
from src.telegram.control_bot.formatters import format_profits_summary


@pytest.fixture
def db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[PriceHistoryDB]:
    database = PriceHistoryDB(state_db=str(tmp_path / "s.db"), history_db=str(tmp_path / "h.db"))
    for i, (buy, sell, fee) in enumerate([(10.0, 12.0, 0.24), (10.0, 11.0, 1.10), (0.0, 50.0, 1.0), (10.0, 13.0, 0.26)], 1):
        database.add_virtual_item(f"T{i}", buy, 0)
        database.record_virtual_sale(i, sell, fee)
    database.mark_listed(4, "offer-4", 13.0)
    database.record_virtual_sale(4, 13.0, 0.26)
    database.set_rollback_refund("offer-4")
    monkeypatch.setattr(views, "price_db", database)
    monkeypatch.setattr(reflection_mod, "price_db", database)
    monkeypatch.setattr(formatters, "get_total_fee_rate", lambda *_a: 0.02)
    monkeypatch.setattr(formatters, "fees_loaded", lambda: True)
    yield database
    database.close()


@pytest.mark.parametrize("detailed", [True, False])
def test_own_and_reverted_items_are_not_trades(db: PriceHistoryDB, detailed: bool) -> None:
    text = format_profits_summary(db.get_virtual_inventory("sold"), [], [], detailed)
    assert "$+1.66" in text
    assert ("Сделок: 2 (прибыльных: 50.0%)" if detailed else "2 сделок, 50% прибыльных") in text
    assert not detailed or "Комиссии: `$1.34`" in text
    assert "Откатов (возвращено): 1" in text


def test_locked_and_listed_items_are_held(db: PriceHistoryDB) -> None:
    db.add_virtual_item("locked", 5.0, 9_000_000_000)
    db.add_virtual_item("own", 0.0, 0)
    db.add_virtual_item("listed", 5.0, 0)
    db.mark_listed(7, "offer-7", 5.0)  # a stop-loss price: 5.00 * 0.98 - 5.00 = -0.10
    text = format_profits_summary([], db.get_virtual_inventory("idle"), db.get_virtual_inventory("listed"))
    assert "Предметов в наличии: 2" in text
    assert "Оценка: `$+0.05`" in text  # locked: 5.00 * 3% = +0.15; listed: -0.10
    assert "Комиссии ещё не загружены" not in text  # без заметки о незагруженных комиссиях


@pytest.mark.parametrize("detailed", [True, False])
def test_a_guessed_fee_is_marked(monkeypatch: pytest.MonkeyPatch, detailed: bool) -> None:
    """Before START the fee list is not loaded: a 2% title is counted at 10%."""
    monkeypatch.setattr(formatters, "fees_loaded", lambda: False)
    item = {"hash_name": "T", "buy_price": 5.0, "sell_price": 5.26}
    assert "взято 10%" in format_profits_summary([], [], [item], detailed)
    assert "взято 10%" not in format_profits_summary([], [item | {"sell_price": None}], [], detailed)


async def test_daily_counts_the_same_trades(db: PriceHistoryDB, monkeypatch: pytest.MonkeyPatch) -> None:
    async def no_dmarket() -> None:
        raise ConnectionError

    monkeypatch.setattr(views, "fetch_equity", no_dmarket)
    text = await views.build_daily_text()
    assert "$+1.66" in text
    assert "Сделок за день: 2 (прибыльных: 1, 50%)" in text


async def test_analysis_does_not_take_the_owners_sale_for_a_profit(
    db: PriceHistoryDB, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(Config, "MIN_TRADES_FOR_ADJUSTMENT", 1)
    monkeypatch.setattr(Config, "SELF_REFLECTION_WINDOW", 50)
    report = await reflection_mod.SelfReflectionEngine().analyze_recent_trades()
    assert report is not None
    assert (report.total_trades_analyzed, report.win_rate) == (2, 0.5)
    assert report.avg_profit_per_trade == pytest.approx(0.83)
    # The confidence moves MIN_SPREAD_PCT, so it still counts all 3 sales of 50
    assert report.confidence == pytest.approx((3 / 50 + 1 - 5 * report.max_drawdown) / 2)
