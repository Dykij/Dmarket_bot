"""Property-based tests (Hypothesis) for money conversions and fee rates.

Each property is checked on hundreds of generated inputs, not on hand-picked examples.
"""

from __future__ import annotations

from hypothesis import given, settings
from hypothesis import strategies as st

from src.utils import fee_utils
from src.utils.units import cents_to_usd, usd_to_cents


@given(st.integers(min_value=0, max_value=10**12))
@settings(max_examples=500)
def test_cents_round_trip_is_exact(cents: int) -> None:
    assert usd_to_cents(cents_to_usd(cents)) == cents


@given(
    st.floats(min_value=0.0, max_value=1e9, allow_nan=False, allow_infinity=False),
    st.floats(min_value=0.0, max_value=1e9, allow_nan=False, allow_infinity=False),
)
@settings(max_examples=500)
def test_usd_to_cents_is_monotonic(a: float, b: float) -> None:
    lo, hi = sorted((a, b))
    assert usd_to_cents(lo) <= usd_to_cents(hi)


@given(st.floats(min_value=0.0, max_value=1e9, allow_nan=False, allow_infinity=False))
@settings(max_examples=500)
def test_usd_to_cents_error_is_at_most_half_a_cent(usd: float) -> None:
    assert abs(usd_to_cents(usd) - usd * 100) <= 0.5 + 1e-6 * max(1.0, usd * 100)


@given(
    st.text(min_size=0, max_size=40),
    st.floats(min_value=0.0, max_value=1e6, allow_nan=False, allow_infinity=False),
    st.integers(min_value=0, max_value=4_102_444_800),
)
@settings(max_examples=300)
def test_sell_fee_is_a_fraction_and_total_fee_is_never_lower(
    title: str, price: float, at: int
) -> None:
    fee_utils.set_fee_schedule(None)  # the list is not loaded: the unknown rate applies
    sell = fee_utils.get_sell_fee_rate(title, price, float(at))
    total = fee_utils.get_total_fee_rate(title, price, float(at))
    assert 0.0 < sell < 1.0
    assert total >= sell
