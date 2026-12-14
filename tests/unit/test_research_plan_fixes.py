"""Tests for the 2026-12-14 fixes from research/dmarket-backtest-plan-2026-12-14.md (Q3-Q4).

- composite_buy_score leaves signals without data out and averages over the rest;
- the pipeline reports adverse_pass only when the adverse check actually ran;
- F3: the last-sales cache fallback keeps only the 30-day window;
- F5: the cache fallback is returned oldest first.
"""

from __future__ import annotations

from unittest.mock import patch

import pytest

from src.analysis.microstructure.signals import composite_buy_score
from src.core.target_sniping import validations as val

DAY = 86400.0

_BASE = {
    "best_ask": 10.0, "best_bid": 11.0, "ask_count": 5, "bid_count": 5,
    "obi": 0.2, "cvd": 1.0, "vpin_val": 0.3, "vwap_discount": 0.05, "vol_regime": "medium",
}


# ── Composite: missing data is not scored ─────────────────────────────────────

def test_composite_omits_components_without_data() -> None:
    score, comps = composite_buy_score(
        **_BASE, ofi=None, adverse_pass=None, kyle_lam=None, hurst_exponent=None, hmm_regime="",
    )
    for key in ("ofi", "adverse", "kyle", "hurst", "hmm_regime", "entropy"):
        assert key not in comps
    # score is the weighted mean over present components only
    weights = {"spread": 2.0, "obi": 1.5, "cvd": 0.5, "vpin": 1.0, "vwap": 1.0, "vol_regime": 0.5,
               "hawkes": 1.5, "bollinger": 1.0, "dema": 0.8, "macd": 0.8}
    assert set(comps) == set(weights)
    expected = sum(comps[k] * w for k, w in weights.items()) / sum(weights.values())
    assert score == pytest.approx(round(expected, 4))


def test_composite_missing_data_no_longer_drags_score_down() -> None:
    """Old behaviour scored a missing adverse check as 0.0 and kyle/hurst/hmm as 0.5."""
    with_data, _ = composite_buy_score(
        **_BASE, ofi=None, adverse_pass=True, kyle_lam=0.0, hurst_exponent=0.7, hmm_regime="BULL",
    )
    without, comps = composite_buy_score(
        **_BASE, ofi=None, adverse_pass=None, kyle_lam=None, hurst_exponent=None, hmm_regime="",
    )
    assert "adverse" not in comps
    assert 0.0 < without < 1.0
    assert with_data > 0.0


def test_composite_failed_adverse_still_scores_zero() -> None:
    _, comps = composite_buy_score(**_BASE, ofi=None, adverse_pass=False)
    assert comps["adverse"] == 0.0


def test_composite_negative_kyle_is_best_score() -> None:
    _, comps = composite_buy_score(**_BASE, ofi=None, adverse_pass=None, kyle_lam=-0.02)
    assert comps["kyle"] == 1.0


# ── adverse_pass reported only when the check ran ─────────────────────────────

def test_check_adverse_selection_reports_whether_it_ran() -> None:
    with patch.object(val.Config, "ADVERSER_SELECTION_ENABLED", False):
        assert val.check_adverse_selection("T", [{"price": 1.0}] * 5) == {"pass": True, "checked": False}
    trades = [{"price": 10.0, "amount": 1, "timestamp": i * DAY, "side": 1} for i in range(5)]
    with (
        patch.object(val.Config, "ADVERSER_SELECTION_ENABLED", True),
        patch("src.analysis.microstructure.adverse_selection_check", return_value=(True, "")),
    ):
        assert val.check_adverse_selection("T", trades) == {"pass": True, "checked": True}


def test_check_adverse_selection_not_checked_when_nothing_computable() -> None:
    # 3 trades on one day: Kyle needs >= 3 returns with flow, Amihud needs >= 2 days -> both None
    trades = [{"price": 10.0 + i, "amount": 1, "timestamp": 1000.0 + i, "side": 1} for i in range(3)]
    from src.analysis.microstructure import amihud_illiquidity, kyle_lambda

    assert kyle_lambda(trades) is None and amihud_illiquidity(trades) is None
    with patch.object(val.Config, "ADVERSER_SELECTION_ENABLED", True):
        assert val.check_adverse_selection("T", trades) == {"pass": True, "checked": False}


def _pipeline_with_adverse(adverse: dict):
    from src.core.target_sniping.microstructure_pipeline import run_microstructure_pipeline

    mod = "src.core.target_sniping.microstructure_pipeline"
    with (
        patch(f"{mod}.Config") as cfg,
        patch(f"{mod}.check_obi", return_value={"pass": True, "signal": 0.0}),
        patch(f"{mod}.check_vwap_filter", return_value={"pass": True, "signal": 0.0}),
        patch(f"{mod}.check_cvd_vpin", return_value={"pass": True, "cvd": 0.0, "vpin": 0.0, "trade_records": []}),
        patch(f"{mod}.check_adverse_selection", return_value=adverse),
        patch(f"{mod}.check_vol_regime", return_value={"pass": True, "regime": "medium"}),
        patch(f"{mod}.check_roll_spread", return_value={"pass": True}),
    ):
        cfg.STRICT_MICROSTRUCTURE_FILTERS = True
        cfg.QUEUE_IMBALANCE_ENABLED = False
        return run_microstructure_pipeline(
            title="T", base_price=10.0, best_ask=10.0, best_bid=11.0, ask_count=5, bid_count=5,
        )


def test_pipeline_adverse_pass_true_only_when_checked() -> None:
    assert _pipeline_with_adverse({"pass": True, "checked": True}).adverse_pass is True
    assert _pipeline_with_adverse({"pass": True, "checked": False}).adverse_pass is None


# ── F3 / F5: sales-cache fallback ─────────────────────────────────────────────

def _cache(now: float) -> dict:
    return {"T": [
        {"price": 12.0, "amount": 1, "timestamp": now - 1 * DAY},
        {"price": 99.0, "amount": 1, "timestamp": now - 45 * DAY},   # outside 30 days
        {"price": 11.0, "amount": 1, "timestamp": now - 3 * DAY},
        {"price": 10.0, "amount": 1, "timestamp": now - 10 * DAY},
    ]}


def test_cache_fallback_drops_trades_older_than_30_days_and_sorts_oldest_first() -> None:
    now = 100 * DAY
    with patch("src.utils.clock.now_ts", return_value=now):
        out = val._cached_sales_in_window(_cache(now), "T")
    assert [s["price"] for s in out] == [10.0, 11.0, 12.0]


def test_cvd_vpin_uses_windowed_sorted_cache_when_db_is_empty() -> None:
    now = 100 * DAY
    with (
        patch("src.utils.clock.now_ts", return_value=now),
        patch.object(val.price_db, "get_trade_history", return_value=[]),
        patch.object(val.Config, "VPIN_ENABLED", False),
    ):
        res = val.check_cvd_vpin("T", _cache(now))
    assert [s["price"] for s in res["trade_records"]] == [10.0, 11.0, 12.0]


def test_vwap_filter_ignores_stale_cached_trades() -> None:
    now = 100 * DAY
    # Only the 45-day-old trade at $99 would make best_ask=$20 look cheap vs VWAP; it must be ignored.
    with (
        patch("src.utils.clock.now_ts", return_value=now),
        patch.object(val.price_db, "get_trade_history", return_value=[]),
        patch.object(val.Config, "VWAP_FILTER_ENABLED", True),
    ):
        res = val.check_vwap_filter("T", 20.0, _cache(now))
    assert res["pass"] is False  # VWAP of the 30-day trades (~11) < ask 20
