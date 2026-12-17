"""Kelly sizing, 2026-12-14 (research/dmarket-backtest-plan-2026-12-14.md, Q3-Q4).

- Kelly <= 0 rejects the buy (no KELLY_FLOOR_PCT stake on a negative edge);
- no max(1.0, wlr) clamp on the win/loss ratio.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.core.target_sniping.filter import _FilterMixin


def _sizing_mixin(win_rate: float, wlr: float, wins: int = 0, losses: int = 0) -> MagicMock:
    mixin = MagicMock(spec=_FilterMixin)
    mixin.risk = MagicMock()
    mixin.risk.get_state.return_value = SimpleNamespace(
        win_rate=win_rate, win_loss_ratio=wlr, total_wins=wins, total_losses=losses,
    )
    return mixin


async def _sizing(mixin: MagicMock, base_price: float = 5.0) -> bool:
    from src.core.target_sniping import buy_decision

    cfg = buy_decision.Config
    with (
        patch("src.core.target_sniping.buy_decision.price_db") as db,
        # pin every Config value the sizing reads: other tests leave Config modified
        patch.object(cfg, "KELLY_ENABLED", True),
        patch.object(cfg, "KELLY_FLOOR_PCT", 3.0),
        patch.object(cfg, "KELLY_FRACTION", 0.5),
        patch.object(cfg, "MAX_POSITION_RISK_PCT", 10.0),
        patch.object(cfg, "OFI_KELLY_BOOST", 0.0),
        patch.object(cfg, "MAX_SNIPING_PRICE_USD", 1000.0),
    ):
        db.run_in_thread = AsyncMock(return_value=[])
        return await _FilterMixin._calculate_position_sizing(
            mixin, title="T", base_price=base_price, effective_balance=1000.0,
            current_balance=1000.0, dynamic_max_price=None,
        )


@pytest.mark.asyncio
async def test_negative_edge_rejects_buy_despite_floor() -> None:
    # Beta(2+1, 2+9).mean = 3/14 ≈ 0.21; wlr 0.5 -> Kelly < 0. Before: max(1.0, wlr) and the 3% floor
    # still allowed a $30 position on a $1000 balance, so a $5 item passed.
    mixin = _sizing_mixin(win_rate=0.55, wlr=0.5, wins=1, losses=9)
    assert await _sizing(mixin, base_price=5.0) is False


@pytest.mark.asyncio
async def test_wlr_below_one_is_not_clamped() -> None:
    # Beta(2+6, 2+4).mean = 8/14 ≈ 0.571; wlr 0.7 -> f = 0.571 - 0.429/0.7 ≈ -0.04 < 0 -> reject.
    # With the old max(1.0, wlr) clamp: 0.571 - 0.429 = 0.143 > 0 -> buy allowed.
    mixin = _sizing_mixin(win_rate=0.55, wlr=0.7, wins=6, losses=4)
    assert await _sizing(mixin, base_price=5.0) is False


@pytest.mark.asyncio
async def test_fallback_path_negative_edge_rejects_buy() -> None:
    # Bayesian path raises -> plain Kelly fallback: 0.55 - 0.45/0.5 = -0.35 -> no position
    mixin = _sizing_mixin(win_rate=0.55, wlr=0.5)
    with patch("src.analysis.algo_pack.ewma.adaptive_kelly_fraction", side_effect=RuntimeError("x")):
        assert await _sizing(mixin, base_price=5.0) is False


@pytest.mark.asyncio
async def test_negative_wlr_rejects_buy() -> None:
    mixin = _sizing_mixin(win_rate=0.7, wlr=-0.5, wins=8, losses=2)
    assert await _sizing(mixin, base_price=5.0) is False
    with patch("src.analysis.algo_pack.ewma.adaptive_kelly_fraction", side_effect=RuntimeError("x")):
        assert await _sizing(mixin, base_price=5.0) is False


@pytest.mark.asyncio
async def test_positive_edge_still_buys() -> None:
    # Beta(2+8, 2+2).mean = 10/14 ≈ 0.714; wlr 1.5 -> f ≈ 0.524 > 0 -> floor/Kelly sizing applies.
    mixin = _sizing_mixin(win_rate=0.7, wlr=1.5, wins=8, losses=2)
    assert await _sizing(mixin, base_price=5.0) is True
