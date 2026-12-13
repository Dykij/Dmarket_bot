"""Audit 2026-12-13 (stage 2, Hawkes): intensity is measured now, relative to the item's own
average trade rate; a single recent trade never reads as a frenzy."""

from __future__ import annotations

import math
from contextlib import ExitStack
from unittest.mock import patch

import pytest

from src.analysis.algo_pack.hawkes import HawkesEstimator, classify_activity_level, hawkes_burst_ratio
from src.core.target_sniping.microstructure_pipeline import MicrostructureResult, run_microstructure_pipeline

DAY = 86400.0


def test_evenly_spaced_trades_reference_value() -> None:
    # 10 trades every g seconds, now = last trade: T = 9g, mean rate = 10/(9g), beta = mean rate
    g = 3600.0
    ts = [k * g for k in range(10)]
    n = 0.5
    expected = (1 - n) + n * sum(math.exp(-(10 / 9) * k) for k in range(10))
    assert hawkes_burst_ratio(ts, now=ts[-1], branching=n) == pytest.approx(expected, rel=1e-12)
    assert classify_activity_level(expected) == "normal"


def test_regular_daily_trading_with_a_fresh_trade_is_normal() -> None:
    ts = [k * DAY for k in range(20)]  # one trade a day for 20 days, now = 1 minute after the last
    now = ts[-1] + 60.0
    rate = 20 / (now - ts[0])
    expected = 0.5 + 0.5 * sum(math.exp(-rate * (now - t)) for t in ts)
    ratio = hawkes_burst_ratio(ts, now=now)
    assert ratio == pytest.approx(expected, rel=1e-12)
    assert classify_activity_level(ratio) == "normal"


def test_cluster_of_trades_is_a_frenzy() -> None:
    base = [k * DAY for k in range(30)]
    now = 30 * DAY
    burst = [now - 600.0 + 100.0 * i for i in range(6)]  # 6 trades in the last 10 minutes
    ratio = hawkes_burst_ratio(base + burst, now=now)
    assert ratio is not None and classify_activity_level(ratio) == "frenzy"


def test_too_few_events_or_future_events_give_none() -> None:
    assert hawkes_burst_ratio([1.0, 2.0, 3.0], now=4.0) is None
    assert hawkes_burst_ratio([10.0 + i for i in range(20)], now=5.0) is None


def test_branching_must_be_stationary() -> None:
    with pytest.raises(ValueError):
        hawkes_burst_ratio([float(i) for i in range(20)], now=20.0, branching=1.0)


def test_update_decays_after_an_event_at_time_zero() -> None:
    est = HawkesEstimator(baseline=0.01, alpha=0.05, beta=0.1)
    est.update(0.0)
    est.update(1000.0)
    # 0.05*e^(-100) + 0.05
    assert est.get_state().excitation == pytest.approx(0.05 * math.exp(-100.0) + 0.05)


def test_intensity_at_decays_from_last_event() -> None:
    est = HawkesEstimator(baseline=0.01, alpha=0.05, beta=0.1)
    est.update(0.0)
    assert est.intensity_at(10.0) == pytest.approx(0.01 + 0.05 * math.exp(-1.0))


def _strict_pipeline_with_trades(trades: list[dict]) -> MicrostructureResult:
    names = {
        "STRICT_MICROSTRUCTURE_FILTERS": True, "OBI_ENABLED": False, "QUEUE_IMBALANCE_ENABLED": False,
        "MULTI_LEVEL_OBI_ENABLED": False, "OFI_ENABLED": False, "VWAP_FILTER_ENABLED": False,
        "VPIN_ENABLED": False, "CVD_ENABLED": False, "ADVERSER_SELECTION_ENABLED": False,
        "VOL_REGIME_ENABLED": False, "ROLL_MODEL_ENABLED": False, "VOLUME_PROFILE_ENABLED": False,
    }
    mod = "src.core.target_sniping.microstructure_pipeline"
    with ExitStack() as st:
        cfg = st.enter_context(patch(f"{mod}.Config"))
        for k, v in names.items():
            setattr(cfg, k, v)
        st.enter_context(patch(f"{mod}.check_obi", return_value={"pass": True, "signal": 0.0}))
        st.enter_context(patch(f"{mod}.check_slippage_at_risk", return_value={"pass": True}))
        st.enter_context(patch(f"{mod}.check_vwap_filter", return_value={"pass": True, "signal": 0.0}))
        st.enter_context(patch(
            f"{mod}.check_cvd_vpin",
            return_value={"pass": True, "cvd": 0.0, "vpin": 0.0, "trade_records": trades},
        ))
        st.enter_context(patch(f"{mod}.check_adverse_selection", return_value={"pass": True}))
        st.enter_context(patch(f"{mod}.check_vol_regime", return_value={"pass": True, "regime": "medium"}))
        st.enter_context(patch(f"{mod}.check_roll_spread", return_value={"pass": True}))
        st.enter_context(patch("src.utils.clock.now_ts", return_value=30 * DAY + 60.0))
        return run_microstructure_pipeline(
            title="T", base_price=10.0, best_ask=10.0, best_bid=12.0, ask_count=5, bid_count=5,
        )


def test_pipeline_daily_trades_pass_hawkes() -> None:
    trades = [{"price": 10.0, "timestamp": k * DAY, "side": 1} for k in range(31)]
    res = _strict_pipeline_with_trades(trades)
    assert res.hawkes_activity in ("quiet", "normal")
    assert "Hawkes" not in res.reason
