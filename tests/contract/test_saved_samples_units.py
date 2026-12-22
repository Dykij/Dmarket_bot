"""Saved DMarket samples: price units, required fields and types.

The samples are read-only answers with ids replaced (tests/fixtures). These checks pin what the
bot relies on: prices are integer cents as strings, fee fractions are fractions, price ranges are
in cents, and the parser turns cents into dollars without losing or inventing values.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from src.api.dmarket_parser import parse_aggregated_prices_from_dict

FIXTURES = Path(__file__).parents[1] / "fixtures"
CENTS = re.compile(r"^\d+$")


def _load(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def test_aggregated_prices_amounts_are_integer_cents_strings() -> None:
    data = _load("dmarket_aggregated_prices_sample.json")
    assert data["aggregatedPrices"], "sample must not be empty"
    for entry in data["aggregatedPrices"]:
        for key in ("orderBestPrice", "offerBestPrice"):
            obj = entry[key]
            assert obj["Currency"] == "USD"
            assert CENTS.match(obj["Amount"]), f"{entry['title']}: {key} is not integer cents"
        for key in ("orderCount", "offerCount"):
            assert CENTS.match(entry[key]), f"{entry['title']}: {key} is not a count"


def test_parser_turns_cents_into_dollars_exactly() -> None:
    data = _load("dmarket_aggregated_prices_sample.json")
    parsed = {p["title"]: p for p in parse_aggregated_prices_from_dict(data)}
    assert len(parsed) == len(data["aggregatedPrices"])
    for entry in data["aggregatedPrices"]:
        got = parsed[entry["title"]]
        assert got["best_bid"] == pytest.approx(int(entry["orderBestPrice"]["Amount"]) / 100)
        assert got["best_ask"] == pytest.approx(int(entry["offerBestPrice"]["Amount"]) / 100)
        assert got["bid_count"] == int(entry["orderCount"])
        assert got["ask_count"] == int(entry["offerCount"])


@pytest.mark.parametrize(
    "amount",
    [None, "", "abc", "12.5", -5, {"x": 1}, [], "  ", 1e30],
)
def test_unexpected_amount_types_do_not_raise(amount: Any) -> None:
    raw = {"aggregatedPrices": [{
        "title": "T", "orderBestPrice": {"Amount": amount}, "offerBestPrice": {"Amount": "100"},
        "orderCount": "1", "offerCount": "1",
    }]}
    (row,) = parse_aggregated_prices_from_dict(raw)  # must not raise
    assert isinstance(row["best_bid"], float)
    assert row["best_ask"] == pytest.approx(1.0)


def test_fee_sample_fractions_and_ranges_are_well_formed() -> None:
    data = _load("dmarket_customized_fees_sample.json")
    assert 0 < float(data["defaultFee"]["fraction"]) < 1
    for item in data["reducedFees"]:
        assert 0 < float(item["fraction"]) < 1
        assert isinstance(item["minPrice"], int) and isinstance(item["maxPrice"], int)
        assert item["minPrice"] <= item["maxPrice"]
        assert isinstance(item["expiresAt"], int)


def test_offers_sample_price_is_integer_cents() -> None:
    data = _load("dmarket_v2_offers_sample.json")
    assert data["items"], "sample must not be empty"
    for item in data["items"]:
        price = item.get("price", {}).get("USD")
        if price is not None:
            assert CENTS.match(str(price)), f"{item.get('title')}: price is not integer cents"
