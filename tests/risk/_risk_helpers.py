"""Shared helpers of the test_risk_limits_and_drawdown family of tests."""

from __future__ import annotations

import sys
from pathlib import Path

from src.risk.risk_manager import (  # noqa: E402
    RiskManager,
)

_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))


# =====================================================================
# Helpers
# =====================================================================

def _make_manager(
    *,
    daily_loss_limit: float = 10.0,
    daily_trade_limit: int = 200,
    max_drawdown_pct: float = 15.0,
    soft_halt_drawdown_pct: float = 5.0,
    initial_equity_usd: float = 0.0,
    pump_detector=None,
) -> RiskManager:
    return RiskManager(
        daily_loss_limit_usd=daily_loss_limit,
        daily_trade_limit=daily_trade_limit,
        max_drawdown_pct=max_drawdown_pct,
        soft_halt_drawdown_pct=soft_halt_drawdown_pct,
        initial_equity_usd=initial_equity_usd,
        pump_detector=pump_detector,
    )
