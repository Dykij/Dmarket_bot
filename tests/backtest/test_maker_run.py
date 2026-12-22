"""Variant C on synthetic quotes with a hand-computed answer."""

from __future__ import annotations

import csv
import gzip
from pathlib import Path

from backtest.collected_data import CollectedSalesIndex, SaleRow, build_sales_index
from backtest.maker_run import load_quotes, run_maker

DAY = 86400
T0 = 1_800_000_000  # any fixed epoch: the test does not depend on the calendar


def _write_snap(dir_: Path, rows: list[dict]) -> None:
    dir_.mkdir(parents=True, exist_ok=True)
    with gzip.open(dir_ / "snap_run37779349000-a1.csv.gz", "wt", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["tick_ts", "recv_ts", "name", "best_ask", "best_bid", "ask_count", "bid_count"])
        w.writeheader()
        w.writerows(rows)


def _daily_quotes(name: str, ask: float, bid: float, days: int) -> list[dict]:
    return [
        {"tick_ts": T0 + d * 3600, "recv_ts": 0, "name": name, "best_ask": ask, "best_bid": bid,
         "ask_count": 5, "bid_count": 5}
        for d in range(days * 24)  # hourly quotes, constant market
    ]


def test_inverted_quotes_are_dropped(tmp_path: Path):
    rows = [
        {"tick_ts": T0, "recv_ts": 0, "name": "X", "best_ask": 10, "best_bid": 8, "ask_count": 1, "bid_count": 1},
        {"tick_ts": T0 + 300, "recv_ts": 0, "name": "X", "best_ask": 7, "best_bid": 8, "ask_count": 1, "bid_count": 1},
        {"tick_ts": T0 + 600, "recv_ts": 0, "name": "X", "best_ask": 0, "best_bid": 8, "ask_count": 1, "bid_count": 1},
    ]
    _write_snap(tmp_path, rows)
    quotes, stats = load_quotes(tmp_path, min_run_id=37779348705)
    assert len(quotes["X"][0]) == 1
    assert stats["inverted_dropped"] == 1
    assert stats["bad_dropped"] == 1


def test_optimistic_fill_has_hand_computed_return(tmp_path: Path):
    # Quote ask 10, bid 8 all the time. Our target = bid + 1c = 8.01.
    # One sale into a target at 8.00 (type Target) fills us at T0 + 1h.
    # Lock 7 days; then a purchase from the showcase at 9.99 (= ask - 1c) fills the sale.
    # Received = 9.99 * (1 - 0.10). Return = 9.99 * 0.9 / 8.01 - 1.
    _write_snap(tmp_path, _daily_quotes("X", 10.0, 8.0, days=40))
    buy_t = T0 + 3600
    sell_t = buy_t + 7 * DAY + 3600
    index = build_sales_index([(
        T0 + 40 * DAY, "r1",
        [SaleRow("X", buy_t, 8.00, "Target"), SaleRow("X", sell_t, 9.99, "Offer")],
        None,
    )])
    out = run_maker(tmp_path, index, min_run_id=37779348705, careful=False, fee=0.10)
    assert out["deals"] == 1
    assert out["unsold_deals"] == 0
    expected = 9.99 * 0.9 / 8.01 - 1
    assert abs(out["mean_return"] - expected) < 1e-9


def test_careful_needs_two_fills_so_one_target_trade_gives_no_deal(tmp_path: Path):
    _write_snap(tmp_path, _daily_quotes("X", 10.0, 8.0, days=40))
    index = build_sales_index([(
        T0 + 40 * DAY, "r1",
        [SaleRow("X", T0 + 3600, 8.00, "Target"), SaleRow("X", T0 + 7 * DAY + 3600, 9.99, "Offer")],
        None,
    )])
    out = run_maker(tmp_path, index, min_run_id=37779348705, careful=True, fee=0.10)
    assert out["deals"] == 0
