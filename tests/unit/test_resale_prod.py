"""Tests for resale_prod.py — PROD-mode helpers for resale pipeline.

Rewritten 2026-08-06: removed all oracle mocks, updated for _current_agg_prices
and fee_utils. Previous tests were broken by oracle removal (Phase 5-6).
"""

from __future__ import annotations

import time
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.core.target_sniping.resale_prod import _ResaleProdMixin
from tests.unit._resale_prod_helpers import _make_listed_item, _make_resale_mixin

# =====================================================================
# _check_external_sales
# =====================================================================


class TestCheckExternalSales:

    @pytest.mark.asyncio
    async def test_no_listed_items_returns_zero(self):
        """Empty listed inventory → 0 detections."""
        mixin = _make_resale_mixin()
        with patch("src.core.target_sniping.resale_prod.price_db") as mock_db:
            mock_db.run_in_thread = AsyncMock(return_value=[])
            result = await _ResaleProdMixin._check_external_sales(mixin, "a8db")
        assert result == 0

    @pytest.mark.asyncio
    async def test_api_error_returns_zero(self):
        """API failure → 0 detections (graceful handling)."""
        mixin = _make_resale_mixin()
        mixin.client.get_user_closed_offers = AsyncMock(side_effect=Exception("API down"))
        with patch("src.core.target_sniping.resale_prod.price_db") as mock_db:
            mock_db.run_in_thread = AsyncMock(return_value=[_make_listed_item()])
            result = await _ResaleProdMixin._check_external_sales(mixin, "a8db")
        assert result == 0

    @pytest.mark.asyncio
    async def test_matched_offer_records_sale(self):
        """Closed offer matching dm_offer_id → records sale."""
        mixin = _make_resale_mixin()
        mixin.client.get_user_closed_offers = AsyncMock(return_value={
            "objects": [{
                "offerId": "offer_001",
                "price_usd": 12.0,  # $12.00
                "status": "successful",
            }],
        })

        async def _mock_run(fn, *args):
            return fn(*args) if callable(fn) else None

        with patch("src.core.target_sniping.resale_prod.price_db") as mock_db:
            mock_db.run_in_thread = AsyncMock(side_effect=_mock_run)
            mock_db.get_virtual_inventory.return_value = [_make_listed_item()]
            mock_db.record_virtual_sale = MagicMock()
            mock_db.update_virtual_status = MagicMock()
            result = await _ResaleProdMixin._check_external_sales(mixin, "a8db")

        assert result == 1
        mock_db.record_virtual_sale.assert_called_once()

    @pytest.mark.asyncio
    async def test_reverted_offer_records_rollback(self):
        """Reverted offer → rollback refund recorded."""
        mixin = _make_resale_mixin()
        mixin.client.get_user_closed_offers = AsyncMock(return_value={
            "objects": [{
                "offerId": "offer_001",
                "price_usd": 12.0,
                "status": "reverted",
            }],
        })

        async def _mock_run(fn, *args):
            return fn(*args) if callable(fn) else None

        with patch("src.core.target_sniping.resale_prod.price_db") as mock_db:
            mock_db.run_in_thread = AsyncMock(side_effect=_mock_run)
            mock_db.get_virtual_inventory.return_value = [_make_listed_item()]
            mock_db.set_rollback_refund = MagicMock()
            mock_db.update_virtual_status = MagicMock()
            mock_db.record_virtual_sale = MagicMock()
            result = await _ResaleProdMixin._check_external_sales(mixin, "a8db")

        assert result == 1
        mock_db.set_rollback_refund.assert_called_once_with("offer_001")

    @pytest.mark.asyncio
    async def test_unmatched_offer_skipped(self):
        """Offer not matching any local item → skipped."""
        mixin = _make_resale_mixin()
        mixin.client.get_user_closed_offers = AsyncMock(return_value={
            "objects": [{"offerId": "unknown_offer", "price_usd": 10.0, "status": "successful"}],
        })

        async def _mock_run(fn, *args):
            return fn(*args) if callable(fn) else None

        with patch("src.core.target_sniping.resale_prod.price_db") as mock_db:
            mock_db.run_in_thread = AsyncMock(side_effect=_mock_run)
            mock_db.get_virtual_inventory.return_value = [_make_listed_item()]
            result = await _ResaleProdMixin._check_external_sales(mixin, "a8db")

        assert result == 0

    @pytest.mark.asyncio
    async def test_no_offer_id_skipped(self):
        """Item with empty dm_offer_id → skipped."""
        mixin = _make_resale_mixin()
        mixin.client.get_user_closed_offers = AsyncMock(return_value={"objects": []})

        async def _mock_run(fn, *args):
            return fn(*args) if callable(fn) else None

        item = _make_listed_item(dm_offer_id="")
        with patch("src.core.target_sniping.resale_prod.price_db") as mock_db:
            mock_db.run_in_thread = AsyncMock(side_effect=_mock_run)
            mock_db.get_virtual_inventory.return_value = [item]
            result = await _ResaleProdMixin._check_external_sales(mixin, "a8db")

        assert result == 0


# =====================================================================
# _check_external_sales — Extended
# =====================================================================


class TestCheckExternalSalesExtended:

    @pytest.mark.asyncio
    async def test_sell_price_fallback_to_listed_price(self):
        """When closed offer has no price, falls back to listed sell_price."""
        mixin = _make_resale_mixin()
        mixin.client.get_user_closed_offers = AsyncMock(return_value={
            "objects": [{
                "offerId": "offer_001",
                "price_usd": 0.0,  # No price in closed record
                "status": "successful",
            }],
        })

        async def _mock_run(fn, *args):
            return fn(*args) if callable(fn) else None

        item = _make_listed_item()
        item["sell_price"] = 12.50
        with patch("src.core.target_sniping.resale_prod.price_db") as mock_db:
            mock_db.run_in_thread = AsyncMock(side_effect=_mock_run)
            mock_db.get_virtual_inventory.return_value = [item]
            mock_db.record_virtual_sale = MagicMock()
            result = await _ResaleProdMixin._check_external_sales(mixin, "a8db")

        assert result == 1
        # Should use sell_price=12.50 from local record
        call_args = mock_db.record_virtual_sale.call_args
        assert call_args[0][1] == 12.50  # sell_price

    @pytest.mark.asyncio
    async def test_sell_price_zero_skips(self):
        """When both closed price and local sell_price are 0, item is skipped."""
        mixin = _make_resale_mixin()
        mixin.client.get_user_closed_offers = AsyncMock(return_value={
            "objects": [{
                "offerId": "offer_001",
                "price_usd": 0.0,
                "status": "successful",
            }],
        })

        async def _mock_run(fn, *args):
            return fn(*args) if callable(fn) else None

        item = _make_listed_item()
        item["sell_price"] = 0
        with patch("src.core.target_sniping.resale_prod.price_db") as mock_db:
            mock_db.run_in_thread = AsyncMock(side_effect=_mock_run)
            mock_db.get_virtual_inventory.return_value = [item]
            result = await _ResaleProdMixin._check_external_sales(mixin, "a8db")

        assert result == 0

    @pytest.mark.asyncio
    async def test_funds_hold_tracked(self):
        """Items with future FinalizationTime get funds_hold recorded."""
        mixin = _make_resale_mixin()
        future_time = time.time() + 86400 * 7  # 7 days from now
        mixin.client.get_user_closed_offers = AsyncMock(return_value={
            "objects": [{
                "offerId": "offer_001",
                "price_usd": 12.0,
                "status": "successful",
                "finalization_time": future_time,
            }],
        })

        async def _mock_run(fn, *args):
            return fn(*args) if callable(fn) else None

        with patch("src.core.target_sniping.resale_prod.price_db") as mock_db:
            mock_db.run_in_thread = AsyncMock(side_effect=_mock_run)
            mock_db.get_virtual_inventory.return_value = [_make_listed_item()]
            mock_db.record_virtual_sale = MagicMock()
            mock_db.set_funds_hold = MagicMock()
            result = await _ResaleProdMixin._check_external_sales(mixin, "a8db")

        assert result == 1
        mock_db.set_funds_hold.assert_called_once()

    @pytest.mark.asyncio
    async def test_risk_record_trade_outcome(self):
        """Successful sale records trade outcome in risk manager."""
        mixin = _make_resale_mixin()
        mixin.risk = MagicMock()
        mixin.client.get_user_closed_offers = AsyncMock(return_value={
            "objects": [{
                "offerId": "offer_001",
                "price_usd": 12.0,
                "status": "successful",
            }],
        })

        async def _mock_run(fn, *args):
            return fn(*args) if callable(fn) else None

        with patch("src.core.target_sniping.resale_prod.price_db") as mock_db:
            mock_db.run_in_thread = AsyncMock(side_effect=_mock_run)
            mock_db.get_virtual_inventory.return_value = [_make_listed_item()]
            mock_db.record_virtual_sale = MagicMock()
            result = await _ResaleProdMixin._check_external_sales(mixin, "a8db")

        assert result == 1
        mixin.risk.record_trade_outcome.assert_called_once()
