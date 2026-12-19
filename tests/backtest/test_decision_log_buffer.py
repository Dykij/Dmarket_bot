# ruff: noqa: F811  (pytest fixtures imported from the helpers module)
"""backtest/decision_log_buffer.py must leave the same decision_logs rows as per-row commits.

backtest.engine is imported inside tests (see test_history_index.py).
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from src.db.price_history import price_db
from tests.backtest._backtest_v2_helpers import (  # noqa: F401
    WARMUP_END,
    _clean_price_db_tables,
)
from tests.backtest.test_history_index import _clean_db, _synthetic_m1_timeline


def _rows() -> list[tuple[Any, ...]]:
    return [
        tuple(r)
        for r in price_db.state_conn.execute(
            "SELECT hash_name, decision, reason, details, timestamp FROM decision_logs ORDER BY id"
        ).fetchall()
    ]


async def _run(timeline: list[Any], batch: bool, inline_db: bool = False) -> dict[str, Any]:
    from backtest import engine
    from src.core.target_sniping import demand_strategy, ranking

    # Module-level caches: without this the second run starts with the OBI history of the first.
    for cache in (
        demand_strategy._obi_history,
        demand_strategy._obi_ewma,
        ranking._trend_cache,
        ranking._prev_best_ask,
    ):
        cache.clear()

    cfg = engine.BacktestConfig(
        start_balance_usd=1000.0,
        warmup_end_ts=WARMUP_END,
        price_history_recording_enabled=True,
        mode="M1",
        tracked_titles=sorted(timeline[0][1]),
        trade_lock_hours=6,
        config_overrides=dict(engine.DECK_PROFILE_2026_12_06),
        history_index=True,
        batch_decision_log=batch,
        inline_db=inline_db,
    )
    tracker = engine.SleepTracker(fast_sleep=True, max_calls_per_tick=20_000)
    tracker.install()
    try:
        return await engine.run_backtest(timeline, cfg, sleep_tracker=tracker)
    finally:
        tracker.uninstall()


@pytest.mark.asyncio
async def test_same_rows_and_result_with_and_without_batching() -> None:
    timeline = _synthetic_m1_timeline()
    _clean_db()  # also restarts row ids, which the fixture leaves where earlier tests stopped
    res_off = await _run(timeline, batch=False)
    rows_off = _rows()
    _clean_db()
    res_on = await _run(timeline, batch=True)

    assert res_on["buy_trades"], "synthetic must exercise buys"
    assert {r[1] for r in rows_off} >= {"scanned", "skip"}
    # Candidates are evaluated concurrently, so the row order varies between runs even without batching.
    assert sorted(_rows()) == sorted(rows_off)
    assert json.dumps(res_on, sort_keys=True, default=str) == json.dumps(res_off, sort_keys=True, default=str)
    assert "log_decision" not in price_db.__dict__


@pytest.mark.asyncio
async def test_rows_of_a_crashed_tick_are_kept(monkeypatch: pytest.MonkeyPatch) -> None:
    from backtest import engine

    async def _log_then_crash(self: Any, game_id: str) -> None:
        price_db.log_decision("Item", "skip", "before crash")
        raise RuntimeError("boom")

    monkeypatch.setattr(engine.SnipingLoop, "run_cycle", _log_then_crash)
    timeline = _synthetic_m1_timeline()[:1]
    with pytest.raises(RuntimeError, match="boom"):
        await _run(timeline, batch=True)

    assert _rows() == [("Item", "skip", "before crash", "", float(timeline[0][0]))]
    assert "log_decision" not in price_db.__dict__
