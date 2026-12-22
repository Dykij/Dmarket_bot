"""Fuzzing of the header and error-body parsers that read DMarket answers."""

from __future__ import annotations

import math

from hypothesis import example, given, settings
from hypothesis import strategies as st

from src.api.dmarket_api_client.backoff import parse_retry_after
from src.api.dmarket_api_client.retry_policy import _parse_error_body


@given(st.text(max_size=60))
@example("nan")
@example("inf")
@example("-inf")
@settings(max_examples=400)
def test_retry_after_is_none_or_a_finite_number(value: str) -> None:
    """A junk Retry-After must not become a NaN or infinite wait."""
    result = parse_retry_after(value)
    assert result is None or math.isfinite(result)


@given(st.text(max_size=300))
@settings(max_examples=400)
def test_error_body_never_raises(text: str) -> None:
    code, message, body = _parse_error_body(text)
    assert code is None or isinstance(code, str)
    assert message is None or isinstance(message, str)
    assert isinstance(body, dict)


def test_infinite_retry_after_does_not_block_the_client_forever() -> None:
    """Found by fuzzing: Retry-After "inf" set the server backoff to infinity."""
    assert parse_retry_after("inf") is None
    assert parse_retry_after("-inf") is None
    assert parse_retry_after("nan") is None
    assert parse_retry_after("30") == 30.0
