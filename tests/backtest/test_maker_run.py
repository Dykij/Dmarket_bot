"""Variant C on synthetic quotes with a hand-computed answer."""

from __future__ import annotations

import csv
import gzip
from pathlib import Path

from backtest.collected_data import SaleRow, build_sales_index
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


def test_four_cases_hand_computed(tmp_path: Path):
    """Profit, loss, unfilled order, censored purchase; numbers computed by hand (fee 10%)."""
    day = 86400
    rows = []
    for d in range(46):
        t = T0 + d * day
        for name in ("X", "Y", "Z", "W"):
            ask, bid = 10.0, 8.0
            if name == "Y" and d >= 8:
                ask, bid = 7.0, 6.5
            rows.append({"tick_ts": t, "recv_ts": 0, "name": name, "best_ask": ask, "best_bid": bid,
                         "ask_count": 5, "bid_count": 5})
    _write_snap(tmp_path, rows)
    index = build_sales_index([(T0 + 46 * day, "r1", [
        SaleRow("X", T0 + day + 3600, 8.00, "Target"),
        SaleRow("X", T0 + 8 * day + 7200, 9.99, "Offer"),
        SaleRow("Y", T0 + day + 3600, 8.00, "Target"),
        SaleRow("Y", T0 + 8 * day + 7200, 7.60, "Offer"),
        SaleRow("W", T0 + 38 * day + 3600, 8.00, "Target"),
    ], None)])
    out = run_maker(tmp_path, index, min_run_id=37779348705, careful=False, fee=0.10)
    assert out["deals"] == 2                      # X and Y; Z never filled, W censored
    assert out["unresolved_purchases"] == 1       # W: bought on day 38, no exit inside the data
    assert out["unsold_deals"] == 0
    assert abs(out["mean_return"] - (9.99 * 0.9 / 8.01 - 1 - 0.15) / 2) < 1e-9
    assert out["orders"] == 43                    # X 14 + Y 1 + Z 15 + W 13, counted by hand
    careful = run_maker(tmp_path, index, min_run_id=37779348705, careful=True, fee=0.10)
    assert careful["deals"] == 0                  # careful needs two target fills; there is one
