# ruff: noqa: F811  (pytest fixtures imported from the helpers module)
"""What is recorded after DMarket answered to a buy."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest

from src.core.target_sniping import execution as _exec_mod
from tests.fixtures import dmarket_v2 as dm
from tests.unit._execution_helpers import (  # noqa: F401
    _env,
    _make_item,
    _make_mixin,
    _mock_notifier,
    _patch_execution,
)


class TestBoughtItemsMatching:
    """Linking a purchase to the DMarket item id."""

    @pytest.mark.asyncio
    async def test_real_response_has_no_item_id_to_attach(self, _patch_execution):
        """Spec v2.0.0: no item ids in the answer, the inventory sync links them later."""
        _exec_mod.Config.DRY_RUN = False
        from src.core.target_sniping.execution import _ExecutionMixin

        mixin = _make_mixin()
        mixin.client.get_market_items_v2 = AsyncMock(return_value=dm.offers_page(dm.market_offer("item_001")))
        mixin.client.buy_items = AsyncMock(return_value=dm.buy_response(started={"offer_item_001": True}))

        await _ExecutionMixin._execute_instant_buys(
            mixin, instant_buys=[_make_item()], current_balance=100.0, game_id="a8db",
        )

        _patch_execution.record_placed_target.assert_called_once()
        _patch_execution.attach_dm_item_id.assert_not_called()

    @pytest.mark.parametrize("dry_run", [True, False])
    @pytest.mark.parametrize("offer_id", ["offer_item_001", ""], ids=["by_offer_id", "by_title"])
    @pytest.mark.asyncio
    async def test_legacy_items_field_is_attached(self, _patch_execution, offer_id, dry_run):
        """Old `Items` field: DMarket v2 never sends it, but the branch still exists in src."""
        _exec_mod.Config.DRY_RUN = dry_run
        from src.core.target_sniping.execution import _ExecutionMixin

        mixin = _make_mixin()
        mixin.client.get_market_items_v2 = AsyncMock(return_value=dm.offers_page(dm.market_offer("item_001")))
        mixin.client.buy_items = AsyncMock(return_value={
            **dm.buy_response(started={"offer_item_001": True}),
            "Items": [{"itemId": "new_dm_001", "title": "AK-47 | Redline", "offerId": offer_id}],
        })

        await _ExecutionMixin._execute_instant_buys(
            mixin, instant_buys=[_make_item()], current_balance=100.0, game_id="a8db",
        )

        _patch_execution.attach_dm_item_id.assert_called()


class TestRareItemMarking:
    """Tests for rare item mark_exclusive (line 410)."""

    @pytest.mark.asyncio
    async def test_rare_item_marked_exclusive(self, _patch_execution):
        _exec_mod.Config.DRY_RUN = True
        from src.core.target_sniping.execution import _ExecutionMixin

        mixin = _make_mixin()
        mixin.client.get_market_items_v2 = AsyncMock(return_value=dm.offers_page(dm.market_offer("item_001", price_cents=1000)))

        await _ExecutionMixin._execute_instant_buys(
            mixin, instant_buys=[_make_item(is_rare=True)],
            current_balance=100.0, game_id="a8db",
        )

        _patch_execution.mark_exclusive.assert_called()


class TestCompetitionSimulation:
    """Tests for competition simulation in DRY (lines 357-361)."""

    @pytest.mark.asyncio
    async def test_competition_snipe_skips_item(self, _patch_execution):
        _exec_mod.Config.DRY_RUN = True
        from src.core.target_sniping.execution import _ExecutionMixin

        mixin = _make_mixin()
        mixin.client.get_market_items_v2 = AsyncMock(return_value=dm.offers_page(dm.market_offer("item_001", price_cents=1000)))
        mixin._simulate_competition = MagicMock(return_value=False)

        await _ExecutionMixin._execute_instant_buys(
            mixin, instant_buys=[_make_item()], current_balance=100.0, game_id="a8db",
        )

        _patch_execution.record_placed_target.assert_not_called()


class TestSpecV2ResponseShapes:
    """Response shapes from the official spec (Trading API v2.0.0,
    docs.dmarket.com/v1/swagger.html, fetched 2026-12-10)."""

    @pytest.mark.asyncio
    async def test_slippage_accepts_spec_v2_offers_response(self, _patch_execution):
        """GET /marketplace-api/v2/offers returns {items, total, cursor} with offerId/priceCents.

        Before the fix the slippage check read only the pre-v2 key "objects", so every
        real response looked empty and every buy was skipped as "listing no longer available".
        """
        _exec_mod.Config.DRY_RUN = True
        from src.core.target_sniping.execution import _ExecutionMixin

        mixin = _make_mixin()
        mixin.client.get_market_items_v2 = AsyncMock(return_value={
            "items": [{
                "offerId": "item_001",
                "priceCents": "1000",
                "attributes": {"title": "AK-47 | Redline"},
                "offerType": "dmarket",
            }],
            "total": "1",
            "cursor": "",
        })

        await _ExecutionMixin._execute_instant_buys(
            mixin, instant_buys=[_make_item()], current_balance=100.0, game_id="a8db",
        )

        mixin.client.buy_items.assert_called_once()
        _patch_execution.add_virtual_item.assert_called()

    def test_tx_failed_blacklists_offer_from_dm_offers_status(self):
        """.dmOffersFailReason has only `code`; the failed offer id is in dmOffersStatus."""
        from src.core.target_sniping.execution import _ExecutionMixin

        mixin = _make_mixin()
        mixin._permanent_failures = set()
        buys = [_make_item(item_id="a"), _make_item(item_id="b")]
        response = {
            "status": "TxFailed",
            "orderId": "o1",
            "txId": "t1",
            "dmOffersFailReason": {"code": "OfferNotFound"},
            "dmOffersStatus": {"offer_a": {"started": False}, "offer_b": {"started": True}},
        }

        for _ in range(2):
            ok, _items = _ExecutionMixin._parse_buy_response(mixin, response, buys)
            assert ok == set()
        assert set(mixin._failed_offer_ids) == {"offer_a"}

        _ExecutionMixin._parse_buy_response(mixin, response, buys)
        assert mixin._permanent_failures == {"offer_a"}
        assert "offer_a" not in mixin._failed_offer_ids

    def test_tx_failed_single_offer_without_status_map(self):
        """No dmOffersStatus and one offer in the request: that offer is the failed one."""
        from src.core.target_sniping.execution import _ExecutionMixin

        mixin = _make_mixin()
        response = {
            "status": "TxFailed", "orderId": "", "txId": "",
            "dmOffersFailReason": {"code": "OfferNotFound"},
        }
        _ExecutionMixin._parse_buy_response(mixin, response, [_make_item()])
        assert set(mixin._failed_offer_ids) == {"offer_item_001"}

    def test_tx_failed_many_offers_without_status_map_blacklists_nothing(self):
        """Several offers and no per-offer status: the failed one is unknown, nothing is guessed."""
        from src.core.target_sniping.execution import _ExecutionMixin

        mixin = _make_mixin()
        response = {
            "status": "TxFailed", "orderId": "", "txId": "",
            "dmOffersFailReason": {"code": "OfferNotFound"},
        }
        _ExecutionMixin._parse_buy_response(
            mixin, response, [_make_item(item_id="a"), _make_item(item_id="b")],
        )
        assert mixin._failed_offer_ids == {}

    def test_tx_failed_all_offers_not_started_blacklists_nothing(self):
        """Every offer of a multi-offer TxFailed is started:false: the missing one is unknown."""
        from src.core.target_sniping.execution import _ExecutionMixin

        mixin = _make_mixin()
        response = {
            "status": "TxFailed", "orderId": "", "txId": "",
            "dmOffersFailReason": {"code": "OfferNotFound"},
            "dmOffersStatus": {"offer_a": {"started": False}, "offer_b": {"started": False}},
        }
        _ExecutionMixin._parse_buy_response(
            mixin, response, [_make_item(item_id="a"), _make_item(item_id="b")],
        )
        assert mixin._failed_offer_ids == {}
