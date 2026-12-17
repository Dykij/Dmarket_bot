"""Float-date detection of pricing.py (fade percent now comes from DMarket, see test_rarity.py)."""

from __future__ import annotations

from src.core.target_sniping.pricing import _is_float_date


# =====================================================================
# Float Date Detection
# =====================================================================


class TestFloatDate:
    """Tests for float-encoded date detection."""

    def test_is_float_date_valid(self) -> None:
        """0.21021992xxx → 21 Feb 1992."""
        assert _is_float_date(0.21021992) is True

    def test_is_float_date_invalid_month(self) -> None:
        """Month 13 is invalid."""
        assert _is_float_date(0.01132000) is False

    def test_is_float_date_invalid_day(self) -> None:
        """Day 32 is invalid."""
        assert _is_float_date(0.32012000) is False

    def test_is_float_date_normal(self) -> None:
        """Random float is not a date."""
        assert _is_float_date(0.12345678) is False
