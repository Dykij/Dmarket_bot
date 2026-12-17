"""Tests for pricing.py — float premium + pattern/phase premium."""

from __future__ import annotations

from src.core.target_sniping.pricing import _PricingMixin


class TestCalculateFloatPremium:

    def test_no_float_returns_one(self):
        assert _PricingMixin._calculate_float_premium({}) == 1.0

    def test_none_float_returns_one(self):
        assert _PricingMixin._calculate_float_premium({"floatPartValue": None}) == 1.0

    def test_invalid_float_returns_one(self):
        assert _PricingMixin._calculate_float_premium({"floatPartValue": "abc"}) == 1.0

    def test_fn_double_zero(self):
        assert _PricingMixin._calculate_float_premium({"floatPartValue": "0.0005"}) == 1.25

    def test_fn_0(self):
        assert _PricingMixin._calculate_float_premium({"floatPartValue": "0.005"}) == 1.20

    def test_fn_1(self):
        assert _PricingMixin._calculate_float_premium({"floatPartValue": "0.020"}) == 1.12

    def test_fn_standard(self):
        assert _PricingMixin._calculate_float_premium({"floatPartValue": "0.050"}) == 1.08

    def test_mw_0(self):
        assert _PricingMixin._calculate_float_premium({"floatPartValue": "0.075"}) == 1.08

    def test_mw_standard(self):
        assert _PricingMixin._calculate_float_premium({"floatPartValue": "0.090"}) == 1.05

    def test_ft_0(self):
        assert _PricingMixin._calculate_float_premium({"floatPartValue": "0.160"}) == 1.15

    def test_bs_0(self):
        assert _PricingMixin._calculate_float_premium({"floatPartValue": "0.455"}) == 1.10

    def test_bs_dirty(self):
        assert _PricingMixin._calculate_float_premium({"floatPartValue": "0.960"}) == 1.30

    def test_round_float_05(self):
        assert _PricingMixin._calculate_float_premium({"floatPartValue": "0.5"}) >= 1.15

    def test_round_float_25(self):
        assert _PricingMixin._calculate_float_premium({"floatPartValue": "0.25"}) >= 1.15

    def test_normal_float_no_premium(self):
        assert _PricingMixin._calculate_float_premium({"floatPartValue": "0.333"}) == 1.0


class TestIsDirtyBs:

    def test_dirty_bs(self):
        assert _PricingMixin.is_dirty_bs({"floatPartValue": "0.96"}) is True

    def test_not_dirty_bs(self):
        assert _PricingMixin.is_dirty_bs({"floatPartValue": "0.50"}) is False

    def test_no_float(self):
        assert _PricingMixin.is_dirty_bs({}) is False

    def test_none_float(self):
        assert _PricingMixin.is_dirty_bs({"floatPartValue": None}) is False

    def test_invalid_float(self):
        assert _PricingMixin.is_dirty_bs({"floatPartValue": "abc"}) is False

    def test_boundary_095(self):
        assert _PricingMixin.is_dirty_bs({"floatPartValue": "0.95"}) is False

    def test_boundary_096(self):
        assert _PricingMixin.is_dirty_bs({"floatPartValue": "0.96"}) is True


class TestIsFloatDate:

    def test_valid_date(self):
        """Valid date float returns True (lines 312-314)."""
        from src.core.target_sniping.pricing import _is_float_date
        # 0.21021992 = 21 Feb 1992
        assert _is_float_date(0.21021992) is True

    def test_invalid_date(self):
        """Invalid date returns False."""
        from src.core.target_sniping.pricing import _is_float_date
        assert _is_float_date(0.50000000) is False

    def test_boundary_date(self):
        """Boundary date (01 Jan 2025)."""
        from src.core.target_sniping.pricing import _is_float_date
        assert _is_float_date(0.01012025) is True
