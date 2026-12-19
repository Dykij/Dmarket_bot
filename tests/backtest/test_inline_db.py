# ruff: noqa: F811  (pytest fixtures imported from the helpers module)
"""BacktestConfig.inline_db must not change the result, and must be undone after the run."""

from __future__ import annotations

import json
from typing import Any

import pytest

from src.db.price_history import core as db_core
from src.db.price_history import price_db
from tests.backtest._backtest_v2_helpers import _clean_price_db_tables  # noqa: F401
from tests.backtest.test_decision_log_buffer import _rows, _run
from tests.backtest.test_history_index import _clean_db, _synthetic_m1_timeline


@pytest.mark.asyncio
async def test_same_rows_and_result_with_and_without_threads(monkeypatch: pytest.MonkeyPatch) -> None:
    submitted: list[Any] = []
    submit = db_core._db_executor.submit

    def _counting_submit(fn: Any, *args: Any, **kwargs: Any) -> Any:
        submitted.append(fn)
        return submit(fn, *args, **kwargs)

    monkeypatch.setattr(db_core._db_executor, "submit", _counting_submit)
    timeline = _synthetic_m1_timeline()
    _clean_db()
    res_threads = await _run(timeline, batch=True)
    rows_threads = _rows()
    assert submitted, "the run without inline_db must go through the thread pool"

    submitted.clear()
    _clean_db()
    res_inline = await _run(timeline, batch=True, inline_db=True)

    assert not submitted
    assert res_inline["buy_trades"], "synthetic must exercise buys"
    assert sorted(_rows()) == sorted(rows_threads)
    assert json.dumps(res_inline, sort_keys=True, default=str) == json.dumps(
        res_threads, sort_keys=True, default=str
    )
    assert "run_in_thread" not in price_db.__dict__


@pytest.mark.asyncio
async def test_thread_pool_is_restored_after_a_crash(monkeypatch: pytest.MonkeyPatch) -> None:
    from backtest import engine

    async def _crash(self: Any, game_id: str) -> None:
        assert "run_in_thread" in price_db.__dict__
        raise RuntimeError("boom")

    monkeypatch.setattr(engine.SnipingLoop, "run_cycle", _crash)
    with pytest.raises(RuntimeError, match="boom"):
        await _run(_synthetic_m1_timeline()[:1], batch=False, inline_db=True)
    assert "run_in_thread" not in price_db.__dict__
