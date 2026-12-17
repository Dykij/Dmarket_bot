"""Unit tests for offers:batchUpdate response handling in reprice_unsold_offers.

Tests run exclusively via public reprice_unsold_offers with real SQLite price_db
and mocked DMarket API client.
"""

from __future__ import annotations

import time
from unittest.mock import AsyncMock

import pytest

from src.config import Config
from src.db.price_history import price_db
from src.utils.fee_utils import get_total_fee_rate
from tests.unit._reprice_helpers import (  # noqa: F401
    ResaleRunner,
    _clean_inventory,
    _get_item,
    _insert_stale_item,
)


@pytest.mark.asyncio
async def test_reprice_all_confirmed(caplog: pytest.LogCaptureFixture) -> None:
    """CONTROL: all items in offers[] -> all updated in DB."""
    id1 = _insert_stale_item(dm_offer_id="off-1", sell_price=20.0)
    id2 = _insert_stale_item(dm_offer_id="off-2", sell_price=30.0)

    client = AsyncMock()
    client.batch_edit_offers_v2.return_value = {
        "offers": [{"id": "off-1"}, {"id": "off-2"}],
        "failed": [],
    }
    runner = ResaleRunner(client=client)

    with caplog.at_level("INFO"):
        await runner.reprice_unsold_offers("a9c0")

    item1 = _get_item(id1)
    item2 = _get_item(id2)
    assert item1["sell_price"] == 19.0
    assert item2["sell_price"] == 28.5
    assert item1["dm_offer_id"] == "off-1"
    assert item2["dm_offer_id"] == "off-2"


@pytest.mark.asyncio
async def test_reprice_partial_failure(caplog: pytest.LogCaptureFixture) -> None:
    """RED: 1 in failed[], 1 in offers[] -> failed item not updated, confirmed updated."""
    t0 = time.time() - 48 * 3600
    id1 = _insert_stale_item(dm_offer_id="off-1", sell_price=20.0)
    id2 = _insert_stale_item(dm_offer_id="off-2", sell_price=30.0)

    with price_db.state_conn:
        price_db.state_conn.execute("UPDATE virtual_inventory SET listed_at = ?", (t0,))

    client = AsyncMock()
    client.batch_edit_offers_v2.return_value = {
        "offers": [{"id": "off-2"}],
        "failed": [
            {
                "offerId": "off-1",
                "code": "OfferNotFound",
                "message": "Offer does not exist",
            }
        ],
    }
    runner = ResaleRunner(client=client)

    with caplog.at_level("WARNING"):
        await runner.reprice_unsold_offers("a9c0")

    item1 = _get_item(id1)
    item2 = _get_item(id2)
    # Item 1 was rejected: price and listed_at MUST NOT change
    assert item1["sell_price"] == 20.0
    assert item1["listed_at"] == pytest.approx(t0, abs=1.0)
    assert item1["dm_offer_id"] == "off-1"

    # Item 2 was confirmed: price updated
    assert item2["sell_price"] == 28.5
    assert item2["dm_offer_id"] == "off-2"

    # WARNING must log offerId, code, and message
    assert "off-1" in caplog.text
    assert "OfferNotFound" in caplog.text
    assert "Offer does not exist" in caplog.text


@pytest.mark.asyncio
async def test_reprice_all_failed(caplog: pytest.LogCaptureFixture) -> None:
    """RED: all in failed[] -> neither updated in DB."""
    t0 = time.time() - 48 * 3600
    id1 = _insert_stale_item(dm_offer_id="off-1", sell_price=20.0)
    id2 = _insert_stale_item(dm_offer_id="off-2", sell_price=30.0)
    with price_db.state_conn:
        price_db.state_conn.execute("UPDATE virtual_inventory SET listed_at = ?", (t0,))

    client = AsyncMock()
    client.batch_edit_offers_v2.return_value = {
        "offers": [],
        "failed": [
            {"offerId": "off-1", "code": "BadPrice", "message": "Price below floor"},
            {"offerId": "off-2", "code": "Locked", "message": "Offer locked"},
        ],
    }
    runner = ResaleRunner(client=client)

    with caplog.at_level("WARNING"):
        await runner.reprice_unsold_offers("a9c0")

    item1 = _get_item(id1)
    item2 = _get_item(id2)
    assert item1["sell_price"] == 20.0
    assert item1["listed_at"] == pytest.approx(t0, abs=1.0)
    assert item2["sell_price"] == 30.0
    assert item2["listed_at"] == pytest.approx(t0, abs=1.0)


@pytest.mark.asyncio
async def test_reprice_empty_response_dict(caplog: pytest.LogCaptureFixture) -> None:
    """RED: empty response {} -> unconfirmed, DB not modified."""
    t0 = time.time() - 48 * 3600
    id1 = _insert_stale_item(dm_offer_id="off-1", sell_price=20.0)
    with price_db.state_conn:
        price_db.state_conn.execute("UPDATE virtual_inventory SET listed_at = ?", (t0,))

    client = AsyncMock()
    client.batch_edit_offers_v2.return_value = {}
    runner = ResaleRunner(client=client)

    with caplog.at_level("WARNING"):
        await runner.reprice_unsold_offers("a9c0")

    item1 = _get_item(id1)
    assert item1["sell_price"] == 20.0
    assert item1["listed_at"] == pytest.approx(t0, abs=1.0)
    assert "unconfirmed" in caplog.text.lower()


@pytest.mark.asyncio
async def test_reprice_none_response(caplog: pytest.LogCaptureFixture) -> None:
    """RED: None response -> unconfirmed, DB not modified."""
    t0 = time.time() - 48 * 3600
    id1 = _insert_stale_item(dm_offer_id="off-1", sell_price=20.0)
    with price_db.state_conn:
        price_db.state_conn.execute("UPDATE virtual_inventory SET listed_at = ?", (t0,))

    client = AsyncMock()
    client.batch_edit_offers_v2.return_value = None
    runner = ResaleRunner(client=client)

    with caplog.at_level("WARNING"):
        await runner.reprice_unsold_offers("a9c0")

    item1 = _get_item(id1)
    assert item1["sell_price"] == 20.0
    assert item1["listed_at"] == pytest.approx(t0, abs=1.0)
    assert "unconfirmed" in caplog.text.lower()


@pytest.mark.asyncio
async def test_reprice_exception_timeout(caplog: pytest.LogCaptureFixture) -> None:
    """CONTROL: TimeoutError in batch_edit_offers_v2 -> warning, DB not modified."""
    t0 = time.time() - 48 * 3600
    id1 = _insert_stale_item(dm_offer_id="off-1", sell_price=20.0)
    with price_db.state_conn:
        price_db.state_conn.execute("UPDATE virtual_inventory SET listed_at = ?", (t0,))

    client = AsyncMock()
    client.batch_edit_offers_v2.side_effect = TimeoutError("Request timed out")
    runner = ResaleRunner(client=client)

    with caplog.at_level("WARNING"):
        await runner.reprice_unsold_offers("a9c0")

    item1 = _get_item(id1)
    assert item1["sell_price"] == 20.0
    assert item1["listed_at"] == pytest.approx(t0, abs=1.0)
    assert "Batch edit failed" in caplog.text


@pytest.mark.asyncio
async def test_reprice_dry_run(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """CONTROL: DRY mode -> client not called, DB not modified."""
    monkeypatch.setattr(Config, "DRY_RUN", True)
    t0 = time.time() - 48 * 3600
    id1 = _insert_stale_item(dm_offer_id="off-1", sell_price=20.0)
    with price_db.state_conn:
        price_db.state_conn.execute("UPDATE virtual_inventory SET listed_at = ?", (t0,))

    client = AsyncMock()
    runner = ResaleRunner(client=client)

    with caplog.at_level("INFO"):
        await runner.reprice_unsold_offers("a9c0")

    client.batch_edit_offers_v2.assert_not_called()
    item1 = _get_item(id1)
    assert item1["sell_price"] == 20.0
    assert item1["listed_at"] == pytest.approx(t0, abs=1.0)
    assert "would be repriced (DRY simulation)" in caplog.text


@pytest.mark.asyncio
@pytest.mark.parametrize("buy", [0.37, 10.0, 50.0, 109.25])
async def test_reprice_never_sends_price_below_net_floor(buy: float) -> None:
    """The price sent to DMarket nets at least buy + 1% AFTER the sell fee, for any old price."""
    fee = get_total_fee_rate()
    accepted = 0
    for step in range(100, 160):
        old = round(buy * step / 100, 2)
        with price_db.state_conn:
            price_db.state_conn.execute("DELETE FROM virtual_inventory")
        _insert_stale_item(buy_price=buy, sell_price=old)
        client = AsyncMock()
        client.batch_edit_offers_v2.return_value = {"offers": [{"id": "off-1"}], "failed": []}
        await ResaleRunner(client=client).reprice_unsold_offers("a8db")
        if client.batch_edit_offers_v2.await_count == 0:
            assert old * 0.95 < buy * 1.01 / (1 - fee) + 0.01, f"old={old} should be repriced"
            continue
        accepted += 1
        sent = client.batch_edit_offers_v2.await_args.args[0][0]["new_price_usd"]
        assert sent * (1 - fee) >= buy * 1.01 - 1e-9, f"old={old} sent={sent}"
    assert accepted > 0
