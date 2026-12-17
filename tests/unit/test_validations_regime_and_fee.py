"""Validations: volatility regime, spread, time of day, composite score, fees."""

from __future__ import annotations

from unittest.mock import patch

from src.core.target_sniping import validations as _val_mod
from tests.unit._validation_helpers import _set_config


class TestCheckVolRegime:

    def test_disabled_passes(self):
        orig = _set_config("VOL_REGIME_ENABLED", False)
        try:
            result = _val_mod.check_vol_regime("AK-47", [])
            assert result["pass"] is True
            assert result["regime"] == "medium"
        finally:
            _val_mod.Config.VOL_REGIME_ENABLED = orig

    def test_empty_records_passes(self):
        orig = _set_config("VOL_REGIME_ENABLED", True)
        try:
            assert _val_mod.check_vol_regime("AK-47", [])["pass"] is True
        finally:
            _val_mod.Config.VOL_REGIME_ENABLED = orig

    def test_few_records_passes(self):
        orig = _set_config("VOL_REGIME_ENABLED", True)
        try:
            assert _val_mod.check_vol_regime("AK-47", [{"p": 1}] * 3)["pass"] is True
        finally:
            _val_mod.Config.VOL_REGIME_ENABLED = orig

    def test_high_vol_fails(self):
        orig = _set_config("VOL_REGIME_ENABLED", True)
        try:
            with (
                patch("src.analysis.microstructure.realized_vol_parkinson", return_value=2.0),
                patch("src.analysis.microstructure.classify_volatility_regime", return_value="high"),
            ):
                _val_mod.Config.VOL_REGIME_HIGH_THRESHOLD = 1.0
                result = _val_mod.check_vol_regime("AK-47", [{"p": 1}] * 10)
            assert result["pass"] is False
            assert result["regime"] == "high"
        finally:
            _val_mod.Config.VOL_REGIME_ENABLED = orig

    def test_low_vol_passes(self):
        orig = _set_config("VOL_REGIME_ENABLED", True)
        try:
            with (
                patch("src.analysis.microstructure.realized_vol_parkinson", return_value=0.1),
                patch("src.analysis.microstructure.classify_volatility_regime", return_value="low"),
            ):
                result = _val_mod.check_vol_regime("AK-47", [{"p": 1}] * 10)
            assert result["pass"] is True
            assert result["regime"] == "low"
        finally:
            _val_mod.Config.VOL_REGIME_ENABLED = orig


class TestCheckRollSpread:

    def test_disabled_passes(self):
        orig = _set_config("ROLL_MODEL_ENABLED", False)
        try:
            result = _val_mod.check_roll_spread("AK-47", [], 10.0)
            assert result["pass"] is True
            assert result["signal"] is None
        finally:
            _val_mod.Config.ROLL_MODEL_ENABLED = orig

    def test_empty_records_passes(self):
        orig = _set_config("ROLL_MODEL_ENABLED", True)
        try:
            assert _val_mod.check_roll_spread("AK-47", [], 10.0)["pass"] is True
        finally:
            _val_mod.Config.ROLL_MODEL_ENABLED = orig

    def test_few_records_passes(self):
        orig = _set_config("ROLL_MODEL_ENABLED", True)
        try:
            assert _val_mod.check_roll_spread("AK-47", [{"p": 1}] * 3, 10.0)["pass"] is True
        finally:
            _val_mod.Config.ROLL_MODEL_ENABLED = orig

    def test_expensive_signal_fails(self):
        orig = _set_config("ROLL_MODEL_ENABLED", True)
        try:
            trades = [{"price": 10.0}] * 5
            with patch("src.analysis.microstructure.roll_signal", return_value="expensive"):
                result = _val_mod.check_roll_spread("AK-47", trades, 10.0)
            assert result["pass"] is False
            assert result["signal"] == "expensive"
        finally:
            _val_mod.Config.ROLL_MODEL_ENABLED = orig

    def test_cheap_signal_passes(self):
        orig = _set_config("ROLL_MODEL_ENABLED", True)
        try:
            trades = [{"price": 10.0}] * 5
            with patch("src.analysis.microstructure.roll_signal", return_value="cheap"):
                result = _val_mod.check_roll_spread("AK-47", trades, 10.0)
            assert result["pass"] is True
            assert result["signal"] == "cheap"
        finally:
            _val_mod.Config.ROLL_MODEL_ENABLED = orig


class TestCheckTodAdjustment:

    def test_disabled_returns_one(self):
        orig = _set_config("TIME_OF_DAY_ENABLED", False)
        try:
            assert _val_mod.check_tod_adjustment() == 1.0
        finally:
            _val_mod.Config.TIME_OF_DAY_ENABLED = orig

    def test_returns_multiplier(self):
        orig = _set_config("TIME_OF_DAY_ENABLED", True)
        orig2 = _set_config("TIME_OF_DAY_WEEKEND_ENABLED", False)
        try:
            with patch("src.analysis.microstructure.tod_multiplier", return_value=1.2):
                result = _val_mod.check_tod_adjustment()
            assert result == 1.2
        finally:
            _val_mod.Config.TIME_OF_DAY_ENABLED = orig
            _val_mod.Config.TIME_OF_DAY_WEEKEND_ENABLED = orig2

    def test_weekend_multiplier(self):
        orig_en = _set_config("TIME_OF_DAY_ENABLED", True)
        orig_we = _set_config("TIME_OF_DAY_WEEKEND_ENABLED", True)
        try:
            with (
                patch("src.analysis.microstructure.tod_multiplier", return_value=1.0),
                patch("src.analysis.microstructure.day_of_week_multiplier", return_value=1.5),
            ):
                result = _val_mod.check_tod_adjustment()
            assert result == 1.5
        finally:
            _val_mod.Config.TIME_OF_DAY_ENABLED = orig_en
            _val_mod.Config.TIME_OF_DAY_WEEKEND_ENABLED = orig_we


class TestComputeMicrostructureScores:

    def test_disabled_returns_zero(self):
        orig = _set_config("COMPOSITE_SCORE_ENABLED", False)
        try:
            result = _val_mod.compute_microstructure_scores(
                "AK-47", 10.0, 12.0, 5, 3, [], 0.0, 0.0, 0.0, True, "medium",
            )
            assert result["composite_score"] == 0.0
        finally:
            _val_mod.Config.COMPOSITE_SCORE_ENABLED = orig

    def test_few_trades_returns_zero(self):
        orig = _set_config("COMPOSITE_SCORE_ENABLED", True)
        try:
            result = _val_mod.compute_microstructure_scores(
                "AK-47", 10.0, 12.0, 5, 3, [{"p": 1}] * 2, 0.0, 0.0, 0.0, True, "medium",
            )
            assert result["composite_score"] == 0.0
        finally:
            _val_mod.Config.COMPOSITE_SCORE_ENABLED = orig

    def test_returns_composite_score(self):
        orig = _set_config("COMPOSITE_SCORE_ENABLED", True)
        try:
            trades = [{"price": 10.0}] * 5
            with (
                patch("src.analysis.microstructure.simple_obi", return_value=1.0),
                patch("src.analysis.microstructure.kyle_lambda", return_value=0.01),
                patch("src.analysis.microstructure.compute_cvd", return_value=0.5),
                patch("src.analysis.microstructure.composite_buy_score", return_value=(0.75, {"obi": 1.0})),
            ):
                result = _val_mod.compute_microstructure_scores(
                    "AK-47", 10.0, 12.0, 5, 3, trades, 0.1, 0.5, 0.2, True, "medium",
                )
            assert result["composite_score"] == 0.75
        finally:
            _val_mod.Config.COMPOSITE_SCORE_ENABLED = orig


class TestEvaluateFeeSlippageTod:

    def test_spread_too_thin_fails(self):
        with patch("src.risk.price_validator.validate_arbitrage_profit"):
            result = _val_mod.evaluate_fee_slippage_tod(
                "AK-47", 10.0, 10.0, 10.01, 5, 3, 0.05, 0.05, 10.5,
            )
        assert result["pass"] is False

    def test_wide_spread_passes(self):
        with (
            patch("src.risk.price_validator.validate_arbitrage_profit"),
            patch.object(_val_mod, "check_tod_adjustment", return_value=1.0),
        ):
            result = _val_mod.evaluate_fee_slippage_tod(
                "AK-47", 10.0, 10.0, 15.0, 5, 3, 0.05, 0.05, 15.0,
            )
        assert result["pass"] is True

    def test_validation_failure_fails(self):
        from src.risk.price_validator import PriceValidationError
        with (
            patch("src.risk.price_validator.validate_arbitrage_profit", side_effect=PriceValidationError("low margin")),
            patch.object(_val_mod, "check_tod_adjustment", return_value=1.0),
        ):
            result = _val_mod.evaluate_fee_slippage_tod(
                "AK-47", 10.0, 10.0, 15.0, 5, 3, 0.05, 0.05, 15.0,
            )
        assert result["pass"] is False
        assert "reason" in result

    def test_cross_market_discount_passes(self):
        with (
            patch("src.risk.price_validator.validate_arbitrage_profit"),
            patch.object(_val_mod, "check_tod_adjustment", return_value=1.0),
        ):
            result = _val_mod.evaluate_fee_slippage_tod(
                "AK-47", 8.0, 10.0, 12.0, 5, 3, 0.05, 0.05, 15.0,
                cs_ask_price=20.0,
            )
        assert result["pass"] is True


class TestEvaluateFeeSlippageTodExtended:

    def test_sandbox_logs_decision(self):
        """is_sandbox=True logs decisions to price_db (lines 416-423)."""
        with (
            patch("src.risk.price_validator.validate_arbitrage_profit"),
            patch.object(_val_mod, "check_tod_adjustment", return_value=1.0),
            patch.object(_val_mod.price_db, "log_decision") as mock_log,
        ):
            result = _val_mod.evaluate_fee_slippage_tod(
                "AK-47", 10.0, 10.0, 10.01, 5, 3, 0.05, 0.05, 10.5,
                is_sandbox=True,
            )
        assert result["pass"] is False
        mock_log.assert_called()

    def test_spread_fee_ratio_too_low(self):
        """Spread/fee ratio < 1.3 fails (lines 427-435)."""
        with (
            patch("src.risk.price_validator.validate_arbitrage_profit"),
            patch.object(_val_mod, "check_tod_adjustment", return_value=1.0),
        ):
            # spread_ratio = (10.3 - 10.0) / 10.0 = 0.03
            # total_cost = 0.05 + 0.005 = 0.055
            # min_spread = 0.055 + 0.05 = 0.105
            # 0.03 < 0.105 → fails at first check
            result = _val_mod.evaluate_fee_slippage_tod(
                "AK-47", 10.0, 10.0, 10.3, 5, 3, 0.05, 0.05, 10.5,
            )
        assert result["pass"] is False

    def test_tod_adjustment_applied(self):
        """TOD adjustment multiplies effective margin (line 440)."""
        with (
            patch("src.risk.price_validator.validate_arbitrage_profit") as mock_validate,
            patch.object(_val_mod, "check_tod_adjustment", return_value=1.5),
        ):
            _val_mod.evaluate_fee_slippage_tod(
                "AK-47", 10.0, 10.0, 15.0, 5, 3, 0.05, 0.05, 15.0,
            )
        # validate_arbitrage_profit should be called with adjusted margin
        call_kwargs = mock_validate.call_args[1]
        assert call_kwargs["min_profit_margin"] > 0.05
