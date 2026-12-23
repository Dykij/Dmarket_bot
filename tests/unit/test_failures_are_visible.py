"""Failures of selling and of the risk limits are in the ordinary log (LOG_LEVEL is INFO by default)."""

from __future__ import annotations

import logging
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.core.target_sniping.cycle_orchestrator import CycleOrchestrator
from src.db.price_history import price_db
from src.risk.risk_manager import RiskManager
from tests.unit._cycle_helpers import _make_ctx, _make_orchestrator


async def test_failed_sale_reprice_and_equity_update_are_warnings(caplog: pytest.LogCaptureFixture) -> None:
    orch = _make_orchestrator()
    orch.deep_scan_counter, orch.reprice_counter = 1, 60
    orch.client.get_real_balance = AsyncMock(return_value=100.0)
    orch.risk.get_state.return_value = MagicMock(current_drawdown_pct=0.0)
    orch.auto_resale.side_effect = RuntimeError("no sale")
    orch.reprice_unsold_offers.side_effect = RuntimeError("no reprice")
    with (
        caplog.at_level(logging.INFO),
        patch("src.core.target_sniping.cycle_orchestrator.price_db") as db,
    ):
        db.run_in_thread = AsyncMock(side_effect=RuntimeError("locked"))
        await CycleOrchestrator._stage_postprocess(orch, _make_ctx())
    for text in ("[RESALE] failed: RuntimeError: no sale", "[REPRICE] failed", "[EQUITY] update failed"):
        assert text in caplog.text


async def test_missing_market_prices_are_a_warning(caplog: pytest.LogCaptureFixture) -> None:
    orch, ctx = _make_orchestrator(), _make_ctx()
    orch.client.get_aggregated_prices = AsyncMock(side_effect=TimeoutError())
    with (
        caplog.at_level(logging.INFO),
        patch.object(CycleOrchestrator, "_maybe_record_price_history", AsyncMock()),
    ):
        assert not await CycleOrchestrator._fetch_and_set_aggregated_prices(orch, ctx)
    assert "[PRICES] aggregated prices unavailable" in caplog.text


def test_unsaved_risk_state_is_an_error(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    manager = RiskManager()
    monkeypatch.setattr(price_db, "save_state", MagicMock(side_effect=OSError("disk full")))
    manager.save_state_to_db()
    assert [r.levelname for r in caplog.records if "save_state_to_db failed" in r.message] == ["ERROR"]


async def test_unknown_balance_is_not_a_drawdown(caplog: pytest.LogCaptureFixture) -> None:
    """The cash counted as $0, so the equity fell to the cost of the inventory."""
    orch = _make_orchestrator()
    orch.deep_scan_counter, orch.reprice_counter = 1, 1
    orch.risk.get_state.return_value = MagicMock(current_drawdown_pct=0.0)
    with (
        caplog.at_level(logging.INFO),
        patch.object(CycleOrchestrator, "_cycle_balance", AsyncMock(side_effect=TimeoutError())),
    ):
        await CycleOrchestrator._stage_postprocess(orch, _make_ctx())
    orch.risk._update_equity.assert_not_called()
    assert "[BALANCE] post-sell check failed: TimeoutError" in caplog.text
