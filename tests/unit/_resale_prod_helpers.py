"""Shared helpers of the test_resale_prod family of tests."""

from __future__ import annotations

import time
from unittest.mock import AsyncMock, MagicMock

from src.core.target_sniping.resale_prod import _ResaleProdMixin


def _make_resale_mixin() -> MagicMock:
    """Create a mixin mock with current architecture (no oracle)."""
    mixin = MagicMock(spec=_ResaleProdMixin)
    mixin.client = AsyncMock()
    mixin._background_tasks = set()
    mixin._current_agg_prices = {}
    return mixin


def _make_listed_item(
    item_id: int = 1,
    hash_name: str = "AK-47 | Redline",
    buy_price: float = 10.0,
    dm_item_id: str = "dm_001",
    dm_offer_id: str = "offer_001",
) -> dict:
    return {
        "id": item_id,
        "hash_name": hash_name,
        "buy_price": buy_price,
        "dm_item_id": dm_item_id,
        "dm_offer_id": dm_offer_id,
        "status": "listed",
        "sell_price": 12.0,
        "acquired_at": time.time() - 86400,
        "rollback_refund": 0,
    }
