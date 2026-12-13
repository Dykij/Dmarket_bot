"""Audit 2026-12-13 (E4): find_gap_price reads real DMarket listing prices (v2 priceCents,
v1 price.USD string cents) and never returns less than min_price."""

from __future__ import annotations

import pytest

from src.analysis.orderbook import find_gap_price


def test_v1_string_cents_do_not_raise() -> None:
    listings = [{"price": {"USD": "1000"}}, {"price": {"USD": "1050"}}, {"price": {"USD": "1300"}}]
    # largest gap 10.50 -> 13.00, list just below the upper edge
    assert find_gap_price(listings, min_price=9.0) == pytest.approx(12.99)


def test_v2_price_cents_are_used() -> None:
    listings = [{"priceCents": 1000}, {"priceCents": 1050}, {"priceCents": 1300}]
    assert find_gap_price(listings, min_price=9.0) == pytest.approx(12.99)


def test_gap_whose_listing_would_undercut_min_is_not_used() -> None:
    listings = [{"priceCents": 900}, {"priceCents": 1001}]
    # only gap 9.00 -> 10.01; listing at 10.00 < min 10.005 -> no usable gap -> fallback min*1.03
    assert find_gap_price(listings, min_price=10.005) == pytest.approx(round(10.005 * 1.03, 2))


def test_unparsable_prices_are_skipped() -> None:
    listings = [{"price": {"USD": "n/a"}}, {"price": None}, {"priceCents": 1000}, {"priceCents": 1200}]
    assert find_gap_price(listings, min_price=9.0) == pytest.approx(11.99)


def test_fewer_than_two_prices_falls_back() -> None:
    assert find_gap_price([{"priceCents": 1000}], min_price=10.0) == pytest.approx(10.3)
