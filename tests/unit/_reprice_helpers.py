"""Shared helpers of the test_resale_reprice_batch_update family of tests."""

from __future__ import annotations

import time
from unittest.mock import AsyncMock

import pytest

from src.config import Config
from src.core.target_sniping.resale import _ResaleMixin
from src.db.price_history import price_db


class ResaleRunner(_ResaleMixin):
    """Stub runner implementing _ResaleMixin with a mock client."""

    def __init__(self, client: AsyncMock | None = None) -> None:
        self.client = client or AsyncMock()


@pytest.fixture(autouse=True)
def _clean_inventory(monkeypatch: pytest.MonkeyPatch):
    """Ensure clean virtual_inventory table before and after each test."""
    monkeypatch.setattr(Config, "DRY_RUN", False)
    monkeypatch.setattr("src.core.target_sniping.resale.REPRICE_DROP_PCT", 5.0)
    with price_db.state_conn:
        price_db.state_conn.execute("DELETE FROM virtual_inventory")
    yield
    with price_db.state_conn:
        price_db.state_conn.execute("DELETE FROM virtual_inventory")


def _insert_stale_item(
    *,
    hash_name: str = "AK-47 | Redline (Field-Tested)",
    buy_price: float = 10.0,
    sell_price: float = 20.0,
    dm_offer_id: str = "off-1",
    dm_item_id: str = "asset-1",
    age_hours: float = 48.0,
) -> int:
    now = time.time()
    listed_at = now - (age_hours * 3600)
    with price_db.state_conn:
        cursor = price_db.state_conn.execute(
            """INSERT INTO virtual_inventory
               (hash_name, buy_price, sell_price, acquired_at, unlock_at,
                status, dm_offer_id, dm_item_id, listed_at)
               VALUES (?, ?, ?, ?, ?, 'listed', ?, ?, ?)""",
            (
                hash_name,
                buy_price,
                sell_price,
                now - 86400 * 3,
                now - 86400 * 2,
                dm_offer_id,
                dm_item_id,
                listed_at,
            ),
        )
        return int(cursor.lastrowid)


def _get_item(row_id: int) -> dict:
    with price_db.state_conn:
        row = price_db.state_conn.execute(
            "SELECT * FROM virtual_inventory WHERE id = ?", (row_id,)
        ).fetchone()
        return dict(row) if row else {}
