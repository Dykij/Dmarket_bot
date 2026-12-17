"""Premiums of the value layers, called directly with real item attributes."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from src.config import Config
from src.core.target_sniping.value_layers import _ValueLayersMixin
from tests.fixtures import dmarket_v2 as dm

FLAGS = ("FLOAT_PREMIUM_ENABLED", "DIRTY_BS_ENABLED", "FILLER_TRACKING_ENABLED", "PATTERN_PREMIUM_ENABLED",
         "FLOAT_DATE_ENABLED", "STICKER_COMBO_ENABLED")


@pytest.fixture(autouse=True)
def _flags_off(monkeypatch: pytest.MonkeyPatch) -> None:
    for flag in FLAGS:
        monkeypatch.setattr(Config, flag, False, raising=False)


def _layers(**attrs) -> _ValueLayersMixin:
    layers = _ValueLayersMixin()
    for name, value in attrs.items():
        setattr(layers, name, value)
    return layers


def _apply(layers: _ValueLayersMixin, price: float = 10.0):
    return layers._apply_value_detection_layers(dm.market_offer("o1", "AK-47 | Redline", price_cents=1000), "T", price, True)


def test_no_premium_leaves_the_market_price() -> None:
    assert _apply(_layers()) == (10.0, False)


@pytest.mark.parametrize("premium, expected", [(1.0, (10.0, False)), (1.19, (11.9, False)), (1.2, (12.0, True))])
def test_float_premium_and_its_rarity_border(monkeypatch, premium, expected) -> None:
    monkeypatch.setattr(Config, "FLOAT_PREMIUM_ENABLED", True, raising=False)
    assert _apply(_layers(_calculate_float_premium=lambda attrs: premium)) == expected


@pytest.mark.parametrize("value, expected", [(1.0, (10.0, False)), (2.0, (11.0, False)), (2.01, (11.0, True)), (6.0, (13.0, True))])
def test_half_of_the_sticker_value_is_added(value, expected) -> None:
    layers = _layers(stickers=SimpleNamespace(calculate_added_value=lambda stickers: value))
    assert layers._apply_sticker_modifiers("T", 10.0, [{"name": "s"}], True, False) == (*expected, False)


def test_luxury_sticker_rejects_the_item(monkeypatch) -> None:
    monkeypatch.setattr(Config, "STICKER_COMBO_ENABLED", True, raising=False)
    monkeypatch.setattr("src.core.target_sniping.value_layers.get_rarity_attributes",
                        lambda item: {"stickers": [{"name": "Sticker | Titan (Holo) | Katowice 2014"}]})
    assert _apply(_layers()) is None


@pytest.mark.parametrize("flag, method", [("DIRTY_BS_ENABLED", "is_dirty_bs"), ("PATTERN_PREMIUM_ENABLED", "_calculate_pattern_premium")])
def test_a_failing_layer_does_not_change_the_price(monkeypatch, flag, method) -> None:
    monkeypatch.setattr(Config, flag, True, raising=False)
    assert _apply(_layers(**{method: MagicMock(side_effect=ValueError("bad float"))})) == (10.0, False)
