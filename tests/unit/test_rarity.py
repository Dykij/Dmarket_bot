"""Rare item recognition: the final list price and the keep-forever flag, v1 and v2 formats."""

from __future__ import annotations

from typing import Any

import pytest

from src.analytics.stickers_evaluator import StickerEvaluator
from src.core.target_sniping.core import SnipingLoop
from src.core.target_sniping.item_utils import get_rarity_attributes, get_skin_family
from src.core.target_sniping.pricing import _PricingMixin
from tests.fixtures import dmarket_v2 as dm

CH = "AK-47 | Case Hardened (Field-Tested)"
CHEAP = "P250 | Sand Dune (Field-Tested)"


def _price(title: str, stickers: list[dict[str, Any]] | None = None, **cs2: Any) -> tuple[float, bool] | None:
    """What the bot would list a $100 item at; no wear by default, so only one layer acts."""
    bot = SnipingLoop.__new__(SnipingLoop)
    bot.stickers = StickerEvaluator()
    item = dm.market_offer(title=title, cs2={"float": "0.333", "stickers": stickers or [], **cs2})
    return bot._apply_value_detection_layers(item, title, 100.0, False)


@pytest.mark.parametrize(("title", "cs2", "expected"), [
    ("★ Karambit | Doppler (Factory New)", {"phase": "ruby"}, 500.0),
    ("★ Karambit | Doppler (Factory New)", {"phase": "black-pearl"}, 400.0),
    ("★ Karambit | Doppler (Factory New)", {"phase": "phase-2"}, 150.0),
    ("★ Karambit | Gamma Doppler (Factory New)", {"phase": "emerald"}, 800.0),
    ("★ Karambit | Gamma Doppler (Factory New)", {"phase": "phase-2"}, 130.0),
    (CH, {"paintSeed": 661}, 300.0),
    ("StatTrak™ " + CH, {"paintSeed": 661}, 300.0),
    (CH, {"paintSeed": 420}, 150.0),
    ("★ Karambit | Marble Fade (Factory New)", {"paintSeed": 412}, 500.0),
    ("★ Karambit | Marble Fade (Factory New)", {"paintSeed": 25}, 150.0),
    ("★ Karambit | Crimson Web (Field-Tested)", {"paintSeed": 34}, 200.0),
    ("★ Karambit | Fade (Factory New)", {"paintSeed": 763, "fadePercent": "98.4"}, 200.0),
    ("★ Karambit | Fade (Factory New)", {"paintSeed": 763, "fadePercent": "95.1"}, 150.0),
    ("★ Karambit | Vanilla", {"paintSeed": 3}, 103.0),
])
def test_rare_v2_item_gets_premium_and_is_kept(title: str, cs2: dict[str, Any], expected: float) -> None:
    assert _price(title, **cs2) == (expected, True)


@pytest.mark.parametrize(("title", "cs2"), [
    ("★ Karambit | Doppler (Factory New)", {"phase": "phase-3"}),
    ("★ Karambit | Fade (Factory New)", {"paintSeed": 999, "fadePercent": "82.2"}),
    ("AK-47 | Redline (Field-Tested)", {"paintSeed": 661}),
    ("Glock-18 | Case Hardened (Field-Tested)", {"paintSeed": 123}),
    ("Operation Breakout Weapon Case", {"float": "0", "paintSeed": 0, "fadePercent": "0"}),
    (CHEAP, {"float": "", "phase": None, "paintSeed": None, "fadePercent": None}),
])
def test_ordinary_v2_item_is_not_rare(title: str, cs2: dict[str, Any]) -> None:
    assert _price(title, **cs2) == (100.0, False)


def test_no_seed_makes_a_cheap_skin_rare() -> None:
    """Without the skin check 428 of these 1000 seeds gave a premium of 1.1x to 5x."""
    assert [s for s in range(1, 1001) if _price(CHEAP, paintSeed=s) != (100.0, False)] == []


@pytest.mark.parametrize(("value", "expected"), [("0.0005", (125.0, True)), ("0.005", (120.0, True)), ("0.02", (112.0, False))])
def test_float_premium(value: str, expected: tuple[float, bool]) -> None:
    assert _price(CHEAP, float=value) == expected


def test_stickers_are_read_and_the_prefix_is_removed() -> None:
    """DMarket sends "Sticker | Team (Holo) | Event"; the price tables have no prefix."""
    holo = [{"name": "Sticker | Virtus.pro (Holo) | Katowice 2015", "slot": 0, "wear": ""}]
    assert _price(CHEAP, stickers=holo) == (105.0, True)  # $200 x 5% x 50%
    assert _price(CHEAP, stickers=[{"name": "Sticker | Titan (Holo) | Katowice 2014"}]) is None  # luxury: skipped


def test_v1_and_v2_formats_give_the_same_attributes() -> None:
    v1 = {"attributes": [{"name": "floatPartValue", "value": "0.2"}, {"name": "paintSeed", "value": 661}, {"name": "phase", "value": "Phase 2"}]}
    v2 = dm.market_offer(cs2={"float": "0.2", "paintSeed": 661, "phase": "phase-2"})
    keys = ("floatPartValue", "paintSeed", "phase", "stickers")
    a, b = get_rarity_attributes(v1), get_rarity_attributes(v2)
    assert [a[k] for k in keys] == [b[k] for k in keys] == ["0.2", 661, "Phase 2", []]


@pytest.mark.parametrize("item", [{}, {"attributes": None}, {"attributes": {}}, {"attributes": {"cs2": None}}, {"attributes": [None]}])
def test_missing_attributes_are_not_an_error(item: dict[str, Any]) -> None:
    attrs = get_rarity_attributes(item)
    assert (_PricingMixin._calculate_pattern_premium(attrs, CH), _PricingMixin._calculate_float_premium(attrs)) == (1.0, 1.0)


def test_skin_family() -> None:
    titles = ("★ Karambit | Marble Fade (Factory New)", "AK-47 | Redline", "Fracture Case", "★ Karambit")
    assert [get_skin_family(t) for t in titles] == ["Marble Fade", "Redline", "", ""]
