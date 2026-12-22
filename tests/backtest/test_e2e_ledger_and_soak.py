"""End-to-end DRY_RUN cycle on the offline stub: buy, lock, sell, money ledger, repeat.

Invariants checked on the stub run (no network, no live DMarket):
- every buy request produced exactly one recorded buy (no double buy);
- cash moves only by closed-trade P&L, and each P&L is sell - fee - buy;
- repeated runs on the same data give identical results (no state leaks between runs);
- memory does not grow across repeated runs (a light soak).
"""

from __future__ import annotations

import json
import resource

import pytest

from tests.backtest.test_decision_log_buffer import _run
from tests.backtest.test_history_index import _clean_db, _synthetic_m1_timeline

TOL = 1e-6


@pytest.mark.asyncio
async def test_stub_cycle_ledger_and_no_double_buy() -> None:
    _clean_db()
    res = await _run(_synthetic_m1_timeline(), batch=True)

    assert res["buy_trades"], "the synthetic run must exercise buys"
    assert res["call_counts"]["buy_items"] == len(res["buy_trades"]), "one buy request, one buy"
    assert res["network_attempts"] == 0

    for trade in res["closed_trades"]:
        expected = trade["sell_price"] - trade["fee"] - trade["buy_price"]
        assert trade["pnl"] == pytest.approx(expected, abs=TOL)

    # Cash = start + realized P&L - cost of positions still held at the end of the timeline.
    # (The timeline may end with positions open; the batch-sale variant leaves more of them.)
    realized = sum(t["pnl"] for t in res["closed_trades"])
    held_cost = sum(p["buy_price"] for p in res["open_positions"])
    assert res["open_positions_count"] == len(res["open_positions"])
    assert res["final_cash_usd"] == pytest.approx(
        res["start_balance_usd"] + realized - held_cost, abs=1e-3
    )
    assert res["daily_realized_pnl"] == pytest.approx(realized, abs=1e-3)


@pytest.mark.asyncio
async def test_repeated_runs_are_identical_and_memory_is_flat() -> None:
    timeline = _synthetic_m1_timeline()
    first = None
    rss_after_warmup = None
    for i in range(8):
        _clean_db()
        res = await _run(timeline, batch=True)
        dumped = json.dumps(res, sort_keys=True, default=str)
        if first is None:
            first = dumped
        else:
            assert dumped == first, f"run {i} differs from run 0: state leaked between runs"
        if i == 2:
            rss_after_warmup = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    growth_kb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss - rss_after_warmup
    assert growth_kb < 50_000, f"peak RSS grew by {growth_kb} KB over 5 runs"
