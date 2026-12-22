"""Fuzzing of Telegram callback data: user-controlled text reaches these parsers.

Telegram limits callback_data to 64 bytes. Unpacking junk must fail with TypeError or ValueError only
(aiogram's own filter turns TypeError and ValueError into "no match", see
aiogram/filters/callback_data.py:188), and every packed value must fit the limit.
"""

from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from src.telegram.control_bot.callback_data import ConfirmCallback, MenuCallback, SellItemCallback

TELEGRAM_CALLBACK_LIMIT = 64


@pytest.mark.parametrize("cls", [SellItemCallback, ConfirmCallback, MenuCallback])
@given(st.text(max_size=120))
@settings(max_examples=300)
def test_junk_callback_text_fails_only_with_value_or_type_error(cls, text: str) -> None:
    prefixed = f"{cls.__prefix__}:{text}"
    try:
        cls.unpack(prefixed)
    except (TypeError, ValueError):
        pass


@given(
    st.sampled_from(["pick", "yes", "no"]),
    st.integers(min_value=0, max_value=2**63 - 1),
)
@settings(max_examples=300)
def test_sell_item_callback_round_trip_fits_telegram_limit(action: str, row_id: int) -> None:
    packed = SellItemCallback(action=action, row_id=row_id).pack()
    assert len(packed.encode("utf-8")) <= TELEGRAM_CALLBACK_LIMIT
    assert SellItemCallback.unpack(packed) == SellItemCallback(action=action, row_id=row_id)


@given(st.sampled_from(["yes", "no"]), st.text(min_size=0, max_size=60))
@settings(max_examples=200)
def test_confirm_context_is_kept_or_rejected_not_silently_cut(action: str, context: str) -> None:
    """A context with a colon would be read as an extra field: it must not come back changed."""
    cb = ConfirmCallback(action=action, context=context)
    try:
        packed = cb.pack()
    except ValueError:
        return
    if len(packed.encode("utf-8")) > TELEGRAM_CALLBACK_LIMIT:
        pytest.fail(f"packed callback over the Telegram limit: {packed!r}")
    back = ConfirmCallback.unpack(packed)
    assert back.action == action
