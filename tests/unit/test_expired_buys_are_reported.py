# ruff: noqa: F811  (pytest fixtures imported from the helpers module)
"""Покупка без ответа, чей предмет не пришёл за 24 ч: закрывается как неудачная, и владелец знает об этом."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.core.target_sniping.resale_prod import _ResaleProdMixin
from tests.unit.test_inventory_v2 import UUID, _client, _v2_item
from tests.unit.test_lost_answers_and_reverts import db  # noqa: F401  (fixture)

TITLE = "AK-47 | Redline (Field-Tested)"


def _age(db, seconds: float) -> None:
    with db.state_conn:
        db.state_conn.execute("UPDATE virtual_inventory SET acquired_at = acquired_at - ?", (seconds,))


def _statuses(db) -> list[tuple[str, str]]:
    return [
        (r["hash_name"], r["status"])
        for r in db.state_conn.execute("SELECT hash_name, status FROM virtual_inventory ORDER BY id")
    ]


def _mixin(client) -> MagicMock:
    mixin = MagicMock()
    mixin.client = client
    return mixin


def test_an_expired_pending_buy_is_closed_as_failed_and_returned_for_the_report(db) -> None:
    db.add_virtual_item(TITLE, 7.5, status="pending")
    _age(db, 100_000)
    assert db.expire_pending_buys(3600) == [(TITLE, 7.5)]
    assert _statuses(db) == [(TITLE, "failed")]


def test_a_fresh_pending_buy_is_not_expired(db) -> None:
    db.add_virtual_item(TITLE, 7.5, status="pending")
    assert db.expire_pending_buys(3600) == []
    assert _statuses(db) == [(TITLE, "pending")]


@pytest.mark.asyncio
async def test_an_item_that_arrives_after_its_buy_was_closed_is_reported_and_not_linked(db) -> None:
    db.add_virtual_item(TITLE, 7.5, status="failed")  # покупку уже закрыли как неудачную
    client = _client({"items": [_v2_item(UUID, TITLE, in_market=True)], "cursor": ""})
    late = AsyncMock()
    with patch("src.core.target_sniping.resale_prod.price_db", db), patch(
        "src.core.target_sniping.resale_prod._report_late_arrival", late
    ):
        await _ResaleProdMixin._sync_real_inventory(_mixin(client), "a8db")
    rows = [dict(r) for r in db.state_conn.execute("SELECT * FROM virtual_inventory ORDER BY id")]
    owner_copy = rows[-1]
    assert owner_copy["dm_item_id"] == UUID and owner_copy["buy_price"] == 0.0  # не привязана к покупке
    late.assert_awaited_once()
    assert late.await_args.args[1:] == (TITLE, 7.5)


@pytest.mark.asyncio
async def test_two_unlinked_buys_of_one_title_give_an_ambiguity_warning(db, caplog) -> None:
    db.add_virtual_item(TITLE, 7.5, status="idle")
    db.add_virtual_item(TITLE, 9.0, status="idle")
    client = _client({"items": [_v2_item(UUID, TITLE, in_market=True)], "cursor": ""})
    with patch("src.core.target_sniping.resale_prod.price_db", db), patch(
        "src.core.target_sniping.resale_prod._record_confirmed_buy", AsyncMock()
    ):
        await _ResaleProdMixin._sync_real_inventory(_mixin(client), "a8db")
    linked = [dict(r) for r in db.state_conn.execute("SELECT buy_price, dm_item_id FROM virtual_inventory ORDER BY id")]
    assert linked[0]["dm_item_id"] == UUID and linked[1]["dm_item_id"] is None  # старейшая, как и раньше
    assert "ambiguous" in caplog.text
