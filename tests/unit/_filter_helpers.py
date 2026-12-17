"""Shared helpers of the test_filter family of tests."""

from __future__ import annotations

from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from src.core.target_sniping.filter import _FilterMixin
from tests.fixtures import dmarket_v2 as dm


async def _call(fn, *args, **kwargs):
    """Stand-in for price_db.run_in_thread: runs the function instead of faking its result."""
    return fn(*args, **kwargs)


def _make_item(
    title: str = "AK-47 | Redline",
    item_id: str = "item_001",
    price_cents: int = 1000,
):
    return dm.market_offer(item_id, title, price_cents=price_cents)


def _make_ms_result(passed=True, reason=""):
    return SimpleNamespace(
        passed=passed, reason=reason, vwap_signal=0.0, cvd=0.0, vpin=0.0,
        trade_records=[], vol_regime="medium", hawkes_activity="normal",
        bollinger_squeeze="normal", bollinger_pctb=0.5, dema_crossover="neutral",
        macd_signal="neutral", hurst_exponent=None, hmm_regime="", adverse_pass=None,
    )


def _make_mixin() -> MagicMock:
    mixin = MagicMock(spec=_FilterMixin)
    mixin.client = AsyncMock()
    mixin.buy_budget = 100.0
    mixin._extract_and_validate_base_data = _FilterMixin._extract_and_validate_base_data.__get__(mixin)
    mixin._passes_hard_filters = _FilterMixin._passes_hard_filters.__get__(mixin)
    mixin._calculate_financial_viability = _FilterMixin._calculate_financial_viability.__get__(mixin)
    mixin._calculate_position_sizing = _FilterMixin._calculate_position_sizing.__get__(mixin)
    mixin._apply_value_detection_layers = _FilterMixin._apply_value_detection_layers.__get__(mixin)
    mixin._apply_float_and_dirty_premiums = _FilterMixin._apply_float_and_dirty_premiums.__get__(mixin)
    mixin._apply_demand_and_pattern_premiums = _FilterMixin._apply_demand_and_pattern_premiums.__get__(mixin)
    mixin._apply_sticker_modifiers = _FilterMixin._apply_sticker_modifiers.__get__(mixin)
    mixin._apply_float_date_premium = _FilterMixin._apply_float_date_premium.__get__(mixin)
    mixin._check_advanced_market_risks = _FilterMixin._check_advanced_market_risks.__get__(mixin)
    mixin._evaluate_edge_strategies = _FilterMixin._evaluate_edge_strategies.__get__(mixin)
    mixin.liquidity = MagicMock()
    mixin.liquidity.can_spend = MagicMock(return_value=True)
    mixin._diag_cycle_id = -1
    mixin._oracle_price_cache = {}
    mixin._skip_if_locked = AsyncMock(return_value=False)
    mixin._calculate_float_premium = MagicMock(return_value=1.0)
    mixin._calculate_pattern_premium = MagicMock(return_value=1.0)
    mixin.is_dirty_bs = MagicMock(return_value=False)
    mixin.risk = MagicMock()
    risk_result = MagicMock()
    risk_result.allowed = True
    risk_result.reason = ""
    risk_result.adjusted_size_usd = None
    mixin.risk.pre_trade_check = MagicMock(return_value=risk_result)
    mixin.risk.get_state = MagicMock(return_value=MagicMock(
        win_rate=0.55, win_loss_ratio=1.5, total_wins=10, total_losses=5,
    ))
    return mixin


_DEFAULT_CFG = {
    "MIN_PRICE_USD": 0.10, "DRY_RUN": True, "MAX_SNIPING_PRICE_USD": 100.0,
    "MAX_POSITION_RISK_PCT": 10.0, "KELLY_ENABLED": False, "OFI_KELLY_BOOST": 0.0,
    "FLOAT_PREMIUM_ENABLED": False, "DIRTY_BS_ENABLED": False,
    "FILLER_TRACKING_ENABLED": False, "PATTERN_PREMIUM_ENABLED": False,
    "FLOAT_DATE_ENABLED": False, "STRICT_MICROSTRUCTURE_FILTERS": False,
    "USE_LIQUIDITY_FILTER": False, "WASH_TRADING_DETECTION": False,
    "SEASONAL_TIMING_ENABLED": False, "INTRA_MIN_SPREAD_PCT": 0.1,
    "INTRA_LIST_DISCOUNT": 0.01, "FEE_RATE": 0.05, "MIN_SPREAD_PCT": 0.1,
    "WITHDRAWAL_FEE_RATE": 0.0, "MIN_BID_ASK_COUNT": 1,
    "MAX_SAME_ITEM_HOLDINGS": 3, "LOCK_AWARE_CAP_ENABLED": False,
    "TRADE_LOCK_HOURS": 24, "COMMISSION_OPTIMIZER_ENABLED": False,
    "BAIT_DETECTION_ENABLED": False,
}


@contextmanager
def _patch_filter(ms_result=None, cross_market=None, fee_result=None, cfg=None):
    """Context manager that applies all common filter patches."""
    ms_result = ms_result or _make_ms_result()
    cross_market = cross_market or {"provider": None, "bid": 0.0, "is_viable": False}
    fee_result = fee_result or {"pass": True, "reason": None}
    mock_config = MagicMock(**{**_DEFAULT_CFG, **(cfg or {})})

    with (
        patch("src.core.target_sniping.filter.Config", mock_config),
        patch("src.core.target_sniping.buy_decision.Config", mock_config),
        patch("src.core.target_sniping.value_layers.Config", mock_config),
        patch("src.core.target_sniping.filter.price_db") as mock_db,
        patch("src.core.target_sniping.buy_decision.price_db", mock_db),
        patch("src.core.target_sniping.filter.price_db.run_in_thread", new_callable=AsyncMock, side_effect=_call),
        patch("src.core.target_sniping.filter.run_microstructure_pipeline", return_value=ms_result),
        patch("src.core.target_sniping.buy_decision.evaluate_fee_slippage_tod", return_value=fee_result),
        patch("src.core.target_sniping.filter.check_bait_detection", return_value={"pass": True}),
        patch("src.core.target_sniping.filter.validate_volatility"),
    ):
        mock_db.has_target_been_placed.return_value = False
        mock_db.is_crashing.return_value = False
        mock_db.get_recent_prices.return_value = [(10.0, 1000)] * 20
        mock_db.get_liquidity_metrics.return_value = {"is_liquid": True, "reason": "", "total_sales": 10}
        mock_db.detect_wash_trading.return_value = True
        mock_db.get_virtual_inventory_locked_value.return_value = 0.0
        mock_db.record_missed_opportunity = MagicMock()
        mock_db.log_decision = MagicMock()
        yield mock_db
