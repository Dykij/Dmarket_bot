"""Fuzzing (Hypothesis) of the parsers that read DMarket answers.

Input is arbitrary JSON-like data: wrong types, nulls, nested junk. A parser may reject an entry,
but it must not crash the caller, and it must return a value of the promised type.
"""

from __future__ import annotations

import json
from typing import Any

from hypothesis import given, settings
from hypothesis import strategies as st

from src.api.dmarket_parser import parse_aggregated_prices, parse_aggregated_prices_from_dict
from src.utils.fee_schedule import FeeSchedule, parse_customized_fees

JSON_LIKE = st.recursive(
    st.none() | st.booleans() | st.integers() | st.floats(allow_nan=False) | st.text(max_size=20),
    lambda children: st.lists(children, max_size=4) | st.dictionaries(st.text(max_size=12), children, max_size=4),
    max_leaves=25,
)


@given(st.text(max_size=400))
@settings(max_examples=400)
def test_aggregated_prices_text_never_raises(raw: str) -> None:
    assert isinstance(parse_aggregated_prices(raw), list)


@given(JSON_LIKE)
@settings(max_examples=400)
def test_aggregated_prices_dict_never_raises(data: Any) -> None:
    assert isinstance(parse_aggregated_prices_from_dict(data if isinstance(data, dict) else {}), list)


@given(
    st.fixed_dictionaries(
        {"defaultFee": JSON_LIKE, "reducedFees": st.lists(JSON_LIKE, max_size=6)},
        optional={"x": JSON_LIKE},
    )
)
@settings(max_examples=500)
def test_customized_fees_never_raises_on_junk_entries(resp: dict[str, Any]) -> None:
    """A junk entry costs that one title its reduced fee; it must not break the whole schedule."""
    if not isinstance(resp.get("defaultFee"), dict):
        resp["defaultFee"] = {"fraction": "0.1", "minAmount": 1}
    schedule = parse_customized_fees(resp)
    assert isinstance(schedule, FeeSchedule)
    assert json.dumps(resp, default=str)  # the input itself stays serialisable
