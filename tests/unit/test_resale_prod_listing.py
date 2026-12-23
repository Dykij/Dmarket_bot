"""Listing unlocked items on DMarket and inventory sync."""

from __future__ import annotations

import time
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.core.target_sniping.resale_prod import _ResaleProdMixin
from tests.unit._resale_prod_helpers import _make_resale_mixin

# =====================================================================
# _prod_list_unlocked
# =====================================================================


class TestProdListUnlocked:

    @pytest.mark.asyncio
    async def test_no_items_returns_early(self):
        """Empty items list → no-op, no batch API call."""
        mixin = _make_resale_mixin()
        mixin.client.create_sell_offers_batch = AsyncMock()

        mock_get_inv = MagicMock(name="get_virtual_inventory")
        mock_get_inv.return_value = []

        async def _mock_run(fn, *args):
            if fn is mock_get_inv:
                return []
            return MagicMock(fetchone=MagicMock(return_value=None))

        with patch("src.core.target_sniping.resale_prod.price_db") as mock_db:
            mock_db.run_in_thread = AsyncMock(side_effect=_mock_run)
            mock_db.get_virtual_inventory = mock_get_inv
            await _ResaleProdMixin._prod_list_unlocked(mixin, [], "a8db")

        mixin.client.create_sell_offers_batch.assert_not_called()

    @pytest.mark.asyncio
    async def test_no_dm_item_id_skipped(self):
        """Items without dm_item_id are skipped — no batch API call."""
        mixin = _make_resale_mixin()
        mixin.client.create_sell_offers_batch = AsyncMock()

        mock_get_inv = MagicMock(name="get_virtual_inventory")

        async def _mock_run(fn, *args):
            if fn is mock_get_inv:
                return [{"id": 1, "hash_name": "Item", "buy_price": 10.0, "dm_item_id": None}]
            return MagicMock(fetchone=MagicMock(return_value=None))

        with patch("src.core.target_sniping.resale_prod.price_db") as mock_db:
            mock_db.run_in_thread = AsyncMock(side_effect=_mock_run)
            mock_db.get_virtual_inventory = mock_get_inv
            await _ResaleProdMixin._prod_list_unlocked(mixin, [
                {"id": 1, "hash_name": "Item", "buy_price": 10.0, "dm_item_id": None}
            ], "a8db")

        mixin.client.create_sell_offers_batch.assert_not_called()

    @pytest.mark.asyncio
    async def test_zero_buy_price_skipped(self):
        """Items with buy_price=0 are skipped — no batch API call."""
        mixin = _make_resale_mixin()
        mixin.client.create_sell_offers_batch = AsyncMock()

        mock_get_inv = MagicMock(name="get_virtual_inventory")

        async def _mock_run(fn, *args):
            if fn is mock_get_inv:
                return []
            return MagicMock(fetchone=MagicMock(return_value=None))

        with patch("src.core.target_sniping.resale_prod.price_db") as mock_db:
            mock_db.run_in_thread = AsyncMock(side_effect=_mock_run)
            mock_db.get_virtual_inventory = mock_get_inv
            await _ResaleProdMixin._prod_list_unlocked(mixin, [
                {"id": 1, "hash_name": "Item", "buy_price": 0, "dm_item_id": "dm_001", "list_error": None}
            ], "a8db")

        mixin.client.create_sell_offers_batch.assert_not_called()

    @pytest.mark.asyncio
    async def test_list_error_skipped(self):
        """Items with recent list_error are skipped — no batch API call."""
        mixin = _make_resale_mixin()
        mixin.client.create_sell_offers_batch = AsyncMock()

        mock_get_inv = MagicMock(name="get_virtual_inventory")

        async def _mock_run(fn, *args):
            if fn is mock_get_inv:
                return []
            return MagicMock(fetchone=MagicMock(return_value=None))

        with patch("src.core.target_sniping.resale_prod.price_db") as mock_db:
            mock_db.run_in_thread = AsyncMock(side_effect=_mock_run)
            mock_db.get_virtual_inventory = mock_get_inv
            await _ResaleProdMixin._prod_list_unlocked(mixin, [
                {"id": 1, "hash_name": "Item", "buy_price": 10.0, "dm_item_id": "dm_001", "list_error": "API 500"}
            ], "a8db")

        mixin.client.create_sell_offers_batch.assert_not_called()

    @pytest.mark.asyncio
    async def test_margin_too_low_skips(self):
        """Items where best_bid < target_sell are skipped — no batch API call."""
        mixin = _make_resale_mixin()
        mixin._current_agg_prices = {"Item": {"best_bid": 10.10, "best_ask": 10.50}}
        mixin.client.create_sell_offers_batch = AsyncMock()

        mock_get_inv = MagicMock(name="get_virtual_inventory")

        async def _mock_run(fn, *args):
            if fn is mock_get_inv:
                return []
            return MagicMock(fetchone=MagicMock(return_value=None))

        with patch("src.core.target_sniping.resale_prod.price_db") as mock_db:
            mock_db.run_in_thread = AsyncMock(side_effect=_mock_run)
            mock_db.get_virtual_inventory = mock_get_inv
            await _ResaleProdMixin._prod_list_unlocked(mixin, [
                {"id": 1, "hash_name": "Item", "buy_price": 10.0, "dm_item_id": "dm_001", "list_error": None}
            ], "a8db")

        # best_bid (10.10) < target_sell (10.0 * 1.03 / (1 - 0.055) ≈ 10.90) → skipped
        mixin.client.create_sell_offers_batch.assert_not_called()

    @pytest.mark.asyncio
    async def test_successful_listing(self):
        """Valid item with sufficient margin → listed via batch API."""
        mixin = _make_resale_mixin()
        mixin._current_agg_prices = {"AK-47 | Redline": {"best_bid": 15.0, "best_ask": 16.0}}
        mixin.client.create_sell_offers_batch = AsyncMock(return_value={
            "offers": [{"assetId": "dm_001", "id": "offer_001"}],
        })

        mock_get_inv = MagicMock(name="get_virtual_inventory")

        async def _mock_run(fn, *args):
            if fn is mock_get_inv:
                return []
            return MagicMock(fetchone=MagicMock(return_value=None))

        with patch("src.core.target_sniping.resale_prod.price_db") as mock_db:
            mock_db.run_in_thread = AsyncMock(side_effect=_mock_run)
            mock_db.get_virtual_inventory = mock_get_inv
            mock_db.mark_listed = MagicMock()
            await _ResaleProdMixin._prod_list_unlocked(mixin, [
                {"id": 1, "hash_name": "AK-47 | Redline", "buy_price": 10.0, "dm_item_id": "dm_001", "list_error": None}
            ], "a8db")

        mixin.client.create_sell_offers_batch.assert_called_once()


# =====================================================================
# _prod_list_unlocked — Advanced
# =====================================================================


class TestProdListUnlockedAdvanced:

    @pytest.mark.asyncio
    async def test_micro_price_enabled(self):
        """With AS_ENABLED, uses reservation price for listing."""
        mixin = _make_resale_mixin()
        mixin._current_agg_prices = {"AK-47 | Redline": {"best_bid": 15.0, "best_ask": 16.0}}
        mixin.client.create_sell_offers_batch = AsyncMock(return_value={
            "offers": [{"assetId": "dm_001", "id": "offer_001"}],
        })

        mock_get_inv = MagicMock(name="get_virtual_inventory")
        mock_get_recent = MagicMock(name="get_recent_prices")

        async def _mock_run(fn, *args):
            if fn is mock_get_inv:
                return []
            if fn is mock_get_recent:
                return [(14.0, time.time()), (14.5, time.time()), (15.0, time.time())]
            return MagicMock(fetchone=MagicMock(return_value=None))

        with (
            patch("src.core.target_sniping.resale_prod.price_db") as mock_db,
            patch("src.core.target_sniping.resale_pricing.Config") as mock_config,
        ):
            mock_db.run_in_thread = AsyncMock(side_effect=_mock_run)
            mock_db.get_virtual_inventory = mock_get_inv
            mock_db.get_recent_prices = mock_get_recent
            mock_db.mark_listed = MagicMock()
            mock_config.AS_ENABLED = True
            mock_config.AS_RISK_AVERSION = 0.3
            mock_config.AS_TIME_HORIZON_DAYS = 7.0
            mock_config.MAX_SAME_ITEM_HOLDINGS = 3
            mock_config.VWAP_BANDS_ENABLED = False
            mock_config.DOM_GAP_ENABLED = False

            await _ResaleProdMixin._prod_list_unlocked(mixin, [
                {"id": 1, "hash_name": "AK-47 | Redline", "buy_price": 10.0, "dm_item_id": "dm_001", "list_error": None}
            ], "a8db")

        mixin.client.create_sell_offers_batch.assert_called_once()


# =====================================================================
# _sync_real_inventory
# =====================================================================


class TestSyncRealInventory:

    @pytest.mark.asyncio
    async def test_empty_inventory_returns_zero(self):
        mixin = _make_resale_mixin()
        mixin.client.get_user_inventory = AsyncMock(return_value={"objects": []})
        with patch("src.core.target_sniping.resale_prod.price_db") as mock_db:
            mock_db.run_in_thread = AsyncMock(return_value=0)  # no old unanswered buys to close
            result = await _ResaleProdMixin._sync_real_inventory(mixin, "a8db")
        assert result == 0

    @pytest.mark.asyncio
    async def test_api_error_returns_zero(self):
        mixin = _make_resale_mixin()
        mixin.client.get_user_inventory = AsyncMock(side_effect=Exception("API down"))
        with patch("src.core.target_sniping.resale_prod.price_db"):
            result = await _ResaleProdMixin._sync_real_inventory(mixin, "a8db")
        assert result == 0

    @pytest.mark.asyncio
    async def test_already_tracked_item_skipped(self):
        """Items already in virtual_inventory are not re-added."""
        mixin = _make_resale_mixin()
        mixin.client.get_user_inventory = AsyncMock(return_value={
            "objects": [{"itemId": "dm_001", "title": "AK-47 | Redline"}],
        })

        async def _mock_run(fn, *args):
            return fn(*args)

        tracked = {"id": 1, "status": "idle", "rollback_refund": 0}
        with patch("src.core.target_sniping.resale_prod.price_db") as mock_db:
            mock_db.run_in_thread = AsyncMock(side_effect=_mock_run)
            mock_db.find_by_dm_item_id = MagicMock(return_value=tracked)
            result = await _ResaleProdMixin._sync_real_inventory(mixin, "a8db")

        assert result == 0  # No new items linked
