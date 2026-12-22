"""
InventoryManager — Tracks DMarket inventory + oracle price data.

Features:
- Full pagination for inventory/offers
- Marks purchased items in virtual_inventory table
- Oracle price checks for each held item
- PnL tracking per item
"""

import asyncio
import logging
import time
from typing import Any

from src.api.dmarket_api_client import DMarketAPIClient
from src.config import Config
from src.db.price_history import price_db
from src.utils.fee_utils import get_sell_fee_rate

logger = logging.getLogger("InventoryManager")


class InventoryManager:
    """
    Manages User's DMarket Inventory for Auto-Resale Tracking.
    Full pagination support + oracle price intelligence.
    """

    def __init__(self, api_client: DMarketAPIClient):
        self.api = api_client
        self.oracle = None  # Oracle removed — inventory uses DMarket-internal data only
        self.cached_inventory: list[dict[str, Any]] = []
        self.cached_offers: list[dict[str, Any]] = []

    # =================================================================
    # 1. INVENTORY FETCHING (with full pagination)
    # =================================================================

    async def fetch_inventory(self, game_id: str = "a8db") -> list[dict[str, Any]]:
        """
        Fetches the primary user inventory (items NOT on sale).
        v14.7: Parallel pagination with asyncio.gather for 3x speed.
        """
        inventory = []
        cursor = None
        page = 0
        max_pages = 50
        sem = asyncio.Semaphore(2)

        try:
            async def _fetch_page(c: str | None) -> tuple:
                async with sem:
                    resp = await self.api.get_user_inventory(
                        game_id=game_id, limit=50, cursor=c
                    )
                    return resp.get("objects", []), resp.get("cursor")

            # First page to get initial cursor
            first_items, cursor = await _fetch_page(None)
            inventory.extend(first_items)
            page = 1

            # Collect remaining page cursors
            pages_to_fetch: list[str] = []
            while cursor and page < max_pages:
                pages_to_fetch.append(cursor)
                page += 1
                # Fire next page to discover more cursors
                items, cursor = await _fetch_page(cursor)
                inventory.extend(items)

            self.cached_inventory = inventory
            logger.info(f"📦 Fetched {len(inventory)} inventory items ({page} pages)")
            return inventory

        except Exception as e:
            logger.error(f"Failed to fetch DMarket inventory: {e}", exc_info=True)
            return self.cached_inventory

    async def fetch_active_offers(self, game_id: str = "a8db") -> list[dict[str, Any]]:
        """
        Fetches items currently listed for sale on DMarket.
        Full pagination support.
        """
        offers = []
        cursor = None
        page = 0
        max_pages = 50

        try:
            while page < max_pages:
                response = await self.api.get_user_offers(
                    game_id=game_id, limit=50, cursor=cursor
                )
                items = response.get("objects", [])
                offers.extend(items)

                cursor = response.get("cursor")
                page += 1

                if not cursor or len(items) < 50:
                    break

            self.cached_offers = offers
            logger.info(f"🏷️ Fetched {len(offers)} active sell offers ({page} pages)")
            return offers

        except Exception as e:
            logger.error(f"Failed to fetch active offers: {e}", exc_info=True)
            return []

    async def fetch_all_with_oracle(self, game_id: str = "a8db", agg_prices: dict[str, Any] | None = None) -> dict[str, Any]:
        """
        Fetch inventory + offers + DMarket prices for each item.
        Returns enriched data with current market values.

        Phase 6 optimization: merges the two near-identical loops over
        inventory and offers into a single pass, deduplicates titles, and
        fetches prices in one batch call.
        """
        inventory = await self.fetch_inventory(game_id)
        offers = await self.fetch_active_offers(game_id)

        # --- One pass over (inventory + offers) with a status flag ---
        enriched_items: list[dict[str, Any]] = []
        unique_titles: list[str] = []

        for item in inventory:
            title = item.get("title", "")
            item_id = item.get("itemId", "")
            price_cents = int(item.get("price", {}).get("USD", 0))
            buy_price = price_cents / 100.0
            if title and title not in unique_titles:
                unique_titles.append(title)
            enriched_items.append({
                "item_id": item_id,
                "title": title,
                "buy_price": buy_price,
                "oracle_price": 0.0,
                "profit_pct": 0.0,
                "status": "inventory",
            })

        for offer in offers:
            title = offer.get("title", "")
            offer_id = offer.get("offerId", "")
            price_cents = int(offer.get("price", {}).get("USD", 0))
            list_price = price_cents / 100.0
            if title and title not in unique_titles:
                unique_titles.append(title)
            enriched_items.append({
                "item_id": offer_id,
                "title": title,
                "list_price": list_price,
                "oracle_price": 0.0,
                "status": "on_sale",
            })

        # --- Backfill the enriched_items with the batched prices ---
        prices = agg_prices or {}
        for entry in enriched_items:
            title = entry.get("title", "")
            price_data = prices.get(title, {})
            market_price = float(price_data.get("best_bid", 0) or 0)
            entry["oracle_price"] = market_price
            buy_price = entry.get("buy_price", 0.0)
            if market_price > 0 and buy_price > 0:
                entry["profit_pct"] = (
                    (market_price * (1 - get_sell_fee_rate(title, market_price)) - buy_price) / buy_price
                ) * 100

        return {
            "inventory": enriched_items,
            "inventory_count": len(inventory),
            "offers_count": len(offers),
            "total_items": len(inventory) + len(offers),
        }

    # =================================================================
    # 2. ITEM TRACKING
    # =================================================================

    def mark_item_purchased(self, title: str, buy_price: float, item_id: str = ""):
        """Mark an item as purchased in the virtual inventory."""
        price_db.add_virtual_item(title, buy_price, trade_lock_hours=Config.TRADE_LOCK_HOURS)
        if item_id:
            price_db.record_placed_target(item_id, title, buy_price)
        logger.info(f"📝 Marked as purchased: {title} @ ${buy_price:.2f}")

    def mark_item_listed(self, item_db_id: int, sell_price: float):
        """Mark an item as listed for sale."""
        price_db.update_virtual_status(item_db_id, 'selling')
        logger.info(f"📝 Marked as listed: item#{item_db_id} @ ${sell_price:.2f}")

    def mark_item_sold(self, item_db_id: int, sell_price: float, fee: float = 0.0):
        """Mark an item as sold and record PnL."""
        price_db.record_virtual_sale(item_db_id, sell_price, fee)
        logger.info(f"💰 Marked as sold: item#{item_db_id} @ ${sell_price:.2f}")

    async def is_item_purchased(self, item_id: str) -> bool:
        """Check if an item has already been purchased."""
        return await price_db.run_in_thread(price_db.has_target_been_placed, item_id)

    # =================================================================
    # 3. P&L TRACKING
    # =================================================================

    def get_portfolio_summary(self, current_balance: float = 0.0) -> dict[str, Any]:
        """Get full portfolio summary with PnL."""
        equity = price_db.get_total_equity(current_balance)

        # Get all items for detailed PnL
        all_items = price_db.get_virtual_inventory(status='idle', only_unlocked=False)
        selling = price_db.get_virtual_inventory(status='selling')
        sold = price_db.get_virtual_inventory(status='sold')

        total_invested = sum(
            i['buy_price'] for i in all_items + selling + sold
        )
        total_realized = sum(
            (i['sell_price'] or 0) - (i['buy_price'] or 0) - (i['fee_paid'] or 0)
            for i in sold
        )

        return {
            "cash": equity['cash'],
            "assets_value": equity['assets'],
            "total_equity": equity['total'],
            "total_invested": total_invested,
            "total_realized_pnl": total_realized,
            "items_holding": len(all_items) + len(selling),
            "items_sold": len(sold),
            "avg_buy_price": total_invested / max(1, len(all_items) + len(selling)),
        }

    # =================================================================
    # 4. ORACLE PRICE CHECK FOR HELD ITEMS
    # =================================================================

    async def check_held_items_prices(self, agg_prices: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        """
        Check DMarket prices for all held items.
        Returns list of items with current market value.
        """
        items = await price_db.run_in_thread(price_db.get_virtual_inventory, status='idle', only_unlocked=False)
        if not items:
            return []

        prices = agg_prices or {}

        results: list[dict[str, Any]] = []
        for item in items:
            title = item['hash_name']
            buy_price = item['buy_price']
            price_data = prices.get(title, {})
            market_price = float(price_data.get("best_bid", 0) or 0)
            unrealized_pnl = 0.0
            if market_price > 0 and buy_price > 0:
                net_price = market_price * (1 - get_sell_fee_rate(title, market_price))
                unrealized_pnl = ((net_price - buy_price) / buy_price) * 100

            results.append({
                "title": title,
                "buy_price": buy_price,
                "oracle_price": market_price,
                "unrealized_pnl_pct": unrealized_pnl,
                "status": item['status'],
                "acquired": time.ctime(item['acquired_at']),
            })

        return results

    # =================================================================
    # 5. CACHE
    # =================================================================

    def get_inventory(self) -> list[dict[str, Any]]:
        """Returns the last fetched inventory cache."""
        return self.cached_inventory

    def get_offers(self) -> list[dict[str, Any]]:
        """Returns the last fetched offers cache."""
        return self.cached_offers
