"""Tests for validations.py — microstructure validation checks."""

from __future__ import annotations

from unittest.mock import patch

from src.core.target_sniping import validations as _val_mod
from tests.unit._validation_helpers import _set_config


class TestCheckBaitDetection:

    def test_disabled_passes(self):
        orig = _set_config("BAIT_DETECTION_ENABLED", False)
        try:
            assert _val_mod.check_bait_detection("AK-47", 10.0)["pass"] is True
        finally:
            _val_mod.Config.BAIT_DETECTION_ENABLED = orig

    def test_no_prices_passes(self):
        orig = _set_config("BAIT_DETECTION_ENABLED", True)
        try:
            with patch.object(_val_mod.price_db, "get_recent_prices", return_value=[]):
                assert _val_mod.check_bait_detection("AK-47", 10.0)["pass"] is True
        finally:
            _val_mod.Config.BAIT_DETECTION_ENABLED = orig

    def test_stable_prices_pass(self):
        orig = _set_config("BAIT_DETECTION_ENABLED", True)
        try:
            prices = [(10.0, 1000.0), (10.0, 1001.0), (10.0, 1002.0)]
            with patch.object(_val_mod.price_db, "get_recent_prices", return_value=prices):
                assert _val_mod.check_bait_detection("AK-47", 10.0)["pass"] is True
        finally:
            _val_mod.Config.BAIT_DETECTION_ENABLED = orig

    def test_rapid_changes_fails(self):
        orig_bait = _set_config("BAIT_DETECTION_ENABLED", True)
        orig_max = _val_mod.Config.BAIT_MAX_PRICE_CHANGES
        try:
            _val_mod.Config.BAIT_MAX_PRICE_CHANGES = 1
            prices = [(10.0, 1000.0), (15.0, 1001.0), (8.0, 1002.0), (20.0, 1003.0)]
            with patch.object(_val_mod.price_db, "get_recent_prices", return_value=prices):
                assert _val_mod.check_bait_detection("AK-47", 10.0)["pass"] is False
        finally:
            _val_mod.Config.BAIT_DETECTION_ENABLED = orig_bait
            _val_mod.Config.BAIT_MAX_PRICE_CHANGES = orig_max


class TestCheckOBI:

    def test_disabled_passes(self):
        orig = _set_config("OBI_ENABLED", False)
        try:
            assert _val_mod.check_obi(5, 3, 10.0, 12.0)["pass"] is True
        finally:
            _val_mod.Config.OBI_ENABLED = orig

    def test_zero_asks_passes(self):
        assert _val_mod.check_obi(0, 3, 10.0, 12.0)["pass"] is True

    def test_zero_bids_passes(self):
        assert _val_mod.check_obi(5, 0, 10.0, 12.0)["pass"] is True

    def test_good_obi_passes(self):
        orig_en = _set_config("OBI_ENABLED", True)
        orig_ratio = _val_mod.Config.OBI_MIN_RATIO
        try:
            _val_mod.Config.OBI_MIN_RATIO = 0.5
            result = _val_mod.check_obi(5, 10, 10.0, 12.0)
            assert result["pass"] is True
            assert result["signal"] > 0.5
        finally:
            _val_mod.Config.OBI_ENABLED = orig_en
            _val_mod.Config.OBI_MIN_RATIO = orig_ratio

    def test_bad_obi_fails(self):
        orig_en = _set_config("OBI_ENABLED", True)
        orig_ratio = _val_mod.Config.OBI_MIN_RATIO
        try:
            _val_mod.Config.OBI_MIN_RATIO = 5.0
            result = _val_mod.check_obi(10, 1, 10.0, 12.0)
            assert result["pass"] is False
        finally:
            _val_mod.Config.OBI_ENABLED = orig_en
            _val_mod.Config.OBI_MIN_RATIO = orig_ratio


class TestCheckVWAPFilter:

    def test_disabled_passes(self):
        orig = _set_config("VWAP_FILTER_ENABLED", False)
        try:
            assert _val_mod.check_vwap_filter("AK-47", 10.0)["pass"] is True
        finally:
            _val_mod.Config.VWAP_FILTER_ENABLED = orig

    def test_no_sales_passes(self):
        orig = _set_config("VWAP_FILTER_ENABLED", True)
        try:
            with patch.object(_val_mod.price_db, "get_trade_history", return_value=[]):
                assert _val_mod.check_vwap_filter("AK-47", 10.0)["pass"] is True
        finally:
            _val_mod.Config.VWAP_FILTER_ENABLED = orig


class TestCheckCVDVPIN:

    def test_no_trades_passes(self):
        with patch.object(_val_mod.price_db, "get_trade_history", return_value=[]):
            assert _val_mod.check_cvd_vpin("AK-47")["pass"] is True

    def test_few_trades_passes(self):
        trades = [{"price": 10.0, "time": 1000}] * 2
        with patch.object(_val_mod.price_db, "get_trade_history", return_value=trades):
            assert _val_mod.check_cvd_vpin("AK-47")["pass"] is True

    def test_vpin_over_threshold_fails(self):
        trades = [{"price": 10.0, "time": 1000}] * 10
        orig_en = _set_config("VPIN_ENABLED", True)
        orig_thresh = _val_mod.Config.VPIN_THRESHOLD
        try:
            _val_mod.Config.VPIN_THRESHOLD = 0.01
            with (
                patch.object(_val_mod.price_db, "get_trade_history", return_value=trades),
                patch("src.analysis.microstructure.compute_cvd", return_value=0.5),
                patch("src.analysis.microstructure.compute_vpin", return_value=0.9),
            ):
                result = _val_mod.check_cvd_vpin("AK-47")
            assert result["pass"] is False
        finally:
            _val_mod.Config.VPIN_ENABLED = orig_en
            _val_mod.Config.VPIN_THRESHOLD = orig_thresh


class TestCheckAdverseSelection:

    def test_disabled_passes(self):
        orig = _set_config("ADVERSER_SELECTION_ENABLED", False)
        try:
            assert _val_mod.check_adverse_selection("AK-47", [])["pass"] is True
        finally:
            _val_mod.Config.ADVERSER_SELECTION_ENABLED = orig

    def test_empty_records_passes(self):
        orig = _set_config("ADVERSER_SELECTION_ENABLED", True)
        try:
            assert _val_mod.check_adverse_selection("AK-47", [])["pass"] is True
        finally:
            _val_mod.Config.ADVERSER_SELECTION_ENABLED = orig

    def test_few_records_passes(self):
        orig = _set_config("ADVERSER_SELECTION_ENABLED", True)
        try:
            assert _val_mod.check_adverse_selection("AK-47", [{"p": 1}] * 2)["pass"] is True
        finally:
            _val_mod.Config.ADVERSER_SELECTION_ENABLED = orig

    def test_adverse_fail_returns_reason(self):
        orig = _set_config("ADVERSER_SELECTION_ENABLED", True)
        try:
            with patch("src.analysis.microstructure.adverse_selection_check", return_value=(False, "high kyle")):
                result = _val_mod.check_adverse_selection("AK-47", [{"p": 1}] * 5)
            assert result["pass"] is False
            assert "reason" in result
        finally:
            _val_mod.Config.ADVERSER_SELECTION_ENABLED = orig

    def test_adverse_pass(self):
        orig = _set_config("ADVERSER_SELECTION_ENABLED", True)
        try:
            with patch("src.analysis.microstructure.adverse_selection_check", return_value=(True, "")):
                result = _val_mod.check_adverse_selection("AK-47", [{"p": 1}] * 5)
            assert result["pass"] is True
        finally:
            _val_mod.Config.ADVERSER_SELECTION_ENABLED = orig


class TestVWAPFilterExtended:

    def test_sales_cache_fallback(self):
        """Uses sales_cache when DB returns empty (line 64)."""
        orig = _set_config("VWAP_FILTER_ENABLED", True)
        try:
            with (
                patch.object(_val_mod.price_db, "get_trade_history", return_value=[]),
                patch("src.analysis.microstructure.vwap_signal", return_value=0.5),
            ):
                cache = {"AK-47": [{"price": 10.0}] * 5}
                result = _val_mod.check_vwap_filter("AK-47", 10.0, sales_cache=cache)
            assert result["pass"] is True
        finally:
            _val_mod.Config.VWAP_FILTER_ENABLED = orig

    def test_vwap_above_threshold_fails(self):
        """best_ask above VWAP fails (lines 72-75)."""
        orig = _set_config("VWAP_FILTER_ENABLED", True)
        try:
            with (
                patch.object(_val_mod.price_db, "get_trade_history", return_value=[{"price": 10.0}] * 5),
                patch("src.analysis.microstructure.vwap_signal", return_value=None),
                patch("src.analysis.microstructure.compute_vwap", return_value=(10.0, 9.0, 11.0)),
            ):
                result = _val_mod.check_vwap_filter("AK-47", 12.0)
            assert result["pass"] is False
        finally:
            _val_mod.Config.VWAP_FILTER_ENABLED = orig


class TestCVDVPINExtended:

    def test_sales_cache_fallback(self):
        """Uses sales_cache when DB returns empty (line 90)."""
        trades = [{"price": 10.0, "time": 1000}] * 5
        with (
            patch.object(_val_mod.price_db, "get_trade_history", return_value=[]),
            patch("src.analysis.microstructure.compute_cvd", return_value=0.5),
        ):
            result = _val_mod.check_cvd_vpin("AK-47", sales_cache={"AK-47": trades})
        assert result["pass"] is True
        assert result["cvd"] == 0.5

    def test_vpin_disabled_returns_zero(self):
        """VPIN disabled returns 0 (line 95-96)."""
        trades = [{"price": 10.0, "time": 1000}] * 5
        orig = _set_config("VPIN_ENABLED", False)
        try:
            with (
                patch.object(_val_mod.price_db, "get_trade_history", return_value=trades),
                patch("src.analysis.microstructure.compute_cvd", return_value=0.5),
            ):
                result = _val_mod.check_cvd_vpin("AK-47")
            assert result["vpin"] == 0.0
        finally:
            _val_mod.Config.VPIN_ENABLED = orig



