# ruff: noqa: F811  (pytest fixture imported from the helpers module)
"""Связь покупки с предметом инвентаря по attributes.id офера (схема v5), с откатом на название."""

from __future__ import annotations

import logging
from unittest.mock import AsyncMock, patch

import pytest

from src.core.target_sniping.item_utils import get_offer_attr_id
from src.core.target_sniping.resale_prod import _ResaleProdMixin
from tests.unit.test_inventory_v2 import _client, _v2_item
from tests.unit.test_lost_answers_and_reverts import db  # noqa: F401  (fixture)

TITLE = "AK-47 | Redline (Field-Tested)"
OFFER_A = "11111111-aaaa-4aaa-8aaa-111111111111"
OFFER_B = "22222222-bbbb-4bbb-8bbb-222222222222"


def _mixin(client) -> AsyncMock:
    mixin = AsyncMock()
    mixin.client = client
    return mixin


def _rows(db) -> list[dict]:
    return [dict(r) for r in db.state_conn.execute("SELECT * FROM virtual_inventory ORDER BY id")]


async def _sync(db, inventory_item_id: str) -> None:
    client = _client({"items": [_v2_item(inventory_item_id, TITLE, in_market=True)], "cursor": ""})
    with patch("src.core.target_sniping.resale_prod.price_db", db), patch(
        "src.core.target_sniping.resale_prod._record_confirmed_buy", AsyncMock()
    ):
        await _ResaleProdMixin._sync_real_inventory(_mixin(client), "a8db")


def test_schema_v5_adds_the_offer_id_column(db) -> None:
    cols = {r["name"] for r in db.state_conn.execute("PRAGMA table_info(virtual_inventory)")}
    assert "offer_attr_id" in cols
    version = db.state_conn.execute("SELECT MAX(version) FROM schema_version").fetchone()[0]
    assert version == 5


def test_add_virtual_item_stores_the_offer_id_and_defaults_to_null(db) -> None:
    db.add_virtual_item(TITLE, 7.5, offer_attr_id=OFFER_A)
    db.add_virtual_item(TITLE, 7.5)
    first, second = _rows(db)
    assert first["offer_attr_id"] == OFFER_A
    assert second["offer_attr_id"] is None


def test_buy_intent_keeps_the_offer_id_for_recovery(db) -> None:
    db.record_buy_intent([{"title": TITLE, "base_price": 7.5, "item_id": "off-1", "offer_attr_id": OFFER_A}])
    (intent,) = db.open_buy_intents()
    assert intent["purchases"][0]["offer_attr_id"] == OFFER_A


def test_offer_attr_id_is_read_from_the_flat_attributes_dict_only() -> None:
    assert get_offer_attr_id({"attributes": {"id": OFFER_A}}) == OFFER_A
    assert get_offer_attr_id({"offerId": "off-1"}) == ""
    assert get_offer_attr_id({"attributes": [{"key": "id", "value": OFFER_A}]}) == ""


@pytest.mark.asyncio
async def test_an_item_links_to_the_buy_with_the_same_offer_id_not_the_oldest(db) -> None:
    db.add_virtual_item(TITLE, 7.5, offer_attr_id=OFFER_A)  # older row
    db.add_virtual_item(TITLE, 7.5, offer_attr_id=OFFER_B)
    await _sync(db, OFFER_B)
    older, newer = _rows(db)
    assert newer["dm_item_id"] == OFFER_B
    assert older["dm_item_id"] in (None, "")


@pytest.mark.asyncio
async def test_without_a_matching_offer_id_the_link_falls_back_to_the_title(db, caplog) -> None:
    db.add_virtual_item(TITLE, 7.5, offer_attr_id=OFFER_A)
    db.add_virtual_item(TITLE, 7.5)  # id unknown
    with caplog.at_level(logging.WARNING):
        await _sync(db, "33333333-cccc-4ccc-8ccc-333333333333")
    older, _ = _rows(db)
    assert older["dm_item_id"] == "33333333-cccc-4ccc-8ccc-333333333333"
    assert "ambiguous" in caplog.text


@pytest.mark.asyncio
async def test_a_match_by_id_is_not_reported_as_ambiguous(db, caplog) -> None:
    db.add_virtual_item(TITLE, 7.5, offer_attr_id=OFFER_A)
    db.add_virtual_item(TITLE, 7.5, offer_attr_id=OFFER_B)
    with caplog.at_level(logging.WARNING):
        await _sync(db, OFFER_A)
    assert "ambiguous" not in caplog.text
