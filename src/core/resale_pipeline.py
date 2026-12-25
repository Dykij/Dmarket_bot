"""
ResalePipeline — Buy cheap on DMarket → Validate price → Sell on DMarket.

Full cycle:
1. Scan DMarket listings for underpriced items
2. Validate against DMarket aggregated-prices best_bid as reference price
3. Buy items on DMarket
4. Track in virtual inventory
5. List for sale on DMarket at oracle-referenced price + margin
6. Manage inventory (mark items, remember state)

Integrates arXiv improvements:
- Sharpe-adjusted opportunity scoring
- Turnover regularization
- Self-reflection parameter adaptation
- Multi-market price validation
"""

import logging
import time
from typing import Any

from src.api.dmarket_api_client import DMarketAPIClient
from src.config import Config
from src.core.target_sniping.crossed_bids import correct_crossed_bids
from src.db.price_history import price_db
from src.utils.fee_utils import get_sell_fee_rate

logger = logging.getLogger("ResalePipeline")


class ResalePipeline:
    """
    End-to-end buy-sell pipeline using DMarket aggregated-prices best_bid as reference price.
    """

    # (title, reason) of the items the last sell_inventory_items had no price to list at
    no_price: tuple[tuple[str, str], ...] = ()

    def __init__(self, api_client: DMarketAPIClient, risk=None):
        from src.risk.risk_manager import RiskManager

        self.api = api_client
        self.oracle = None  # Oracle removed — pipeline uses DMarket-internal data only
        self._sell_price_cache: dict[str, tuple[float, float]] = (
            {}
        )  # hash_name -> (price, ts)
        self._risk = risk or RiskManager()

    async def sell_inventory_items(self, max_items: int = 10) -> list[dict[str, Any]]:
        """
        List trade-unlocked items for sale on DMarket.

        Phase 5 optimization: replaces per-item aggregated price calls and per-item
        DMarket create_offer calls with two batched calls:
          1. DMarket best_bid (aggregated prices) for all unique titles in 1 call
          2. DMarket batch_create_offers_v2 for all items in 1 call
        """
        self.no_price = ()
        items = await price_db.run_in_thread(
            price_db.get_virtual_inventory, status="idle", only_unlocked=True
        )
        if not items:
            return []

        items = [it for it in items if not it.get("exclusive")]  # sel3:sell-skip-exclusive
        # Price 0 = the owner's own copy, not bought by the bot: there is no profit to compute
        items = [it for it in items if float(it["buy_price"] or 0) > 0]
        if not Config.DRY_RUN:
            # Before the slice: rows without a DMarket id cannot be listed and used up its places
            unlinked = sum(not it["dm_item_id"] for it in items)
            if unlinked:
                logger.warning(f"[SELL] {unlinked} item(s) are not linked to DMarket yet, skipped")
                items = [it for it in items if it["dm_item_id"]]
        if not items:
            return []

        # Prices of all titles come in one request per 100. The slice is after them: items without
        # a bid stay idle and would use up the places on every call
        unique_titles = list({it["hash_name"] for it in items})

        cs_prices = await self._fetch_reference_prices(unique_titles)
        ready_to_list = self._build_ready_to_list(items, cs_prices)[:max_items]

        if not ready_to_list:
            return []

        if Config.DRY_RUN:
            return await self._handle_dry_run(ready_to_list, cs_prices)

        return await self._execute_batch_listing(ready_to_list)

    async def _fetch_reference_prices(
        self, unique_titles: list[str]
    ) -> dict[str, float | None]:
        """Title -> bid, 0 if there is none, None if the buy orders were not read."""
        cs_prices: dict[str, float | None] = {}
        try:
            agg = await self.api.get_aggregated_prices(
                Config.GAME_ID, titles=unique_titles
            )
            await correct_crossed_bids(self.api, Config.GAME_ID, agg)
            cs_prices = {
                title: data.get("best_bid", 0.0) if data.get("bid_known", True) else None
                for title, data in agg.items()
            }
        except Exception as e:
            logger.warning(f"[RESALE] Aggregated prices fetch failed: {type(e).__name__}: {e}")
        return cs_prices

    def _build_ready_to_list(
        self, candidates: list[dict[str, Any]], cs_prices: dict[str, float | None]
    ) -> list[tuple[Any, float, float]]:
        ready_to_list: list[tuple[Any, float, float]] = []
        for item in candidates:
            title = item["hash_name"]
            buy_price = item["buy_price"]
            reference_price = cs_prices.get(title) or 0.0
            if reference_price <= 0:
                # A price made up from the cost may be far below the market: auto-listing skips it too
                # The client leaves out the titles of a failed request
                if title not in cs_prices:
                    reason = "цены от DMarket не получены"
                elif cs_prices[title] is None:
                    reason = "список заявок не прочитан, попробуйте позже"
                else:
                    reason = "нет обычной заявки на покупку"
                logger.warning(f"NOT LISTED: {title}: {reason}")
                self.no_price = (*self.no_price, (title, reason))
                continue

            sell_price = self._calculate_sell_price(
                buy_price=buy_price,
                reference_price=reference_price,
                fee_rate=get_sell_fee_rate(title, reference_price),
            )
            net_after_sell = sell_price * (1 - get_sell_fee_rate(title, sell_price))
            profit_pct = ((net_after_sell - buy_price) / buy_price) * 100
            if profit_pct < Config.MIN_SPREAD_PCT:
                logger.debug(
                    f"Skipping {title}: profit {profit_pct:.1f}% < {Config.MIN_SPREAD_PCT}%"
                )
                continue
            ready_to_list.append((item, sell_price, profit_pct))
        return ready_to_list

    async def _handle_dry_run(
        self, ready_to_list: list[tuple[Any, float, float]], cs_prices: dict[str, float | None]
    ) -> list[dict[str, Any]]:
        listed: list[dict[str, Any]] = []
        for item, sell_price, profit_pct in ready_to_list:
            title = item["hash_name"]
            buy_price = item["buy_price"]
            # `listed`, like auto-listing: the simulation only ever sells `listed` rows
            await price_db.run_in_thread(
                price_db.mark_listed, item["id"], f"sim-{int(time.time())}-{item['id']}", sell_price
            )
            logger.info(
                f"[SIM] LISTED: {title} @ ${sell_price:.2f} | "
                f"Bought: ${buy_price:.2f} | DMarket best_bid: ${cs_prices.get(title, 0):.2f} | "
                f"Profit: {profit_pct:.1f}%"
            )
            listed.append(
                {
                    "title": title,
                    "sell_price": sell_price,
                    "buy_price": buy_price,
                    "profit_pct": profit_pct,
                    "status": "listed_sim",
                }
            )
        return listed

    async def _execute_batch_listing(
        self, ready_to_list: list[tuple[Any, float, float]]
    ) -> list[dict[str, Any]]:
        batch_payload: list[dict[str, Any]] = []
        plan: list[tuple[Any, float, float, str]] = []
        used_assets: set[str] = set()
        for item, sell_price, profit_pct in ready_to_list:
            title = item["hash_name"]
            # Only the row's own asset: a copy found by title could be the owner's
            asset_id = dict(item).get("dm_item_id")
            if not asset_id or asset_id in used_assets:
                logger.warning(
                    f"NOT LISTED: {title} is not linked to a DMarket item yet "
                    f"(the inventory sync of the running bot does it)"
                )
                continue
            batch_payload.append({"asset_id": asset_id, "price_usd": sell_price})
            plan.append((item, sell_price, profit_pct, asset_id))
            used_assets.add(asset_id)

        if not batch_payload:
            return []

        try:
            result = await self.api.batch_create_offers_v2(batch_payload)
        except Exception as e:
            logger.error(f"batch_create_offers_v2 failed: {e}", exc_info=True)
            return []

        offer_id_by_asset: dict[str, str] = {}
        for entry in result.get("offers") or result.get("items") or []:
            aid = entry.get("assetId") or entry.get("asset_id") or ""
            oid = entry.get("id") or entry.get("offerId") or entry.get("offer_id") or ""
            if aid and oid:
                offer_id_by_asset[aid] = oid

        listed: list[dict[str, Any]] = []
        for item, sell_price, profit_pct, asset_id in plan:
            title = item["hash_name"]
            buy_price = item["buy_price"]
            offer_id = offer_id_by_asset.get(asset_id, "")
            if not offer_id:
                logger.warning(f"NOT LISTED: {title} ({asset_id}) — no offer in the DMarket answer")
                continue
            await price_db.run_in_thread(price_db.mark_listed, item["id"], offer_id, sell_price)
            logger.info(
                f"LISTED: {title} @ ${sell_price:.2f} | "
                f"Bought: ${buy_price:.2f} | Profit: {profit_pct:.1f}%"
            )
            listed.append(
                {
                    "title": title,
                    "sell_price": sell_price,
                    "buy_price": buy_price,
                    "profit_pct": profit_pct,
                    "status": "listed",
                    "offer_id": offer_id,
                }
            )
        return listed

    # =================================================================
    # 3. PRICE CALCULATION
    # =================================================================

    def _calculate_sell_price(
        self,
        buy_price: float,
        reference_price: float,
        fee_rate: float,
    ) -> float:
        """
        Calculate optimal sell price on DMarket.
        Strategy: use reference price, ensure minimum profit margin after fees.
        """
        if reference_price <= 0:
            return buy_price * 1.10  # Fallback: 10% margin

        target_sell = reference_price

        # Ensure minimum profit after fees
        min_sell_for_profit = (
            buy_price * (1 + float(Config.MIN_SPREAD_PCT) / 100.0) / (1 - fee_rate)
        )
        target_sell = max(target_sell, min_sell_for_profit)

        # Don't exceed reference price by more than 10%
        max_allowed = reference_price * 1.10
        target_sell = min(target_sell, max_allowed)

        return round(target_sell, 2)

    # =================================================================
    # 4. INVENTORY MANAGEMENT
    # =================================================================

    async def get_inventory_status(self) -> dict[str, Any]:
        """
        Get full inventory status: virtual + real DMarket inventory.
        """
        # Virtual inventory (tracked items)
        virtual_idle = await price_db.run_in_thread(
            price_db.get_virtual_inventory, status="idle", only_unlocked=False
        )
        virtual_selling = await price_db.run_in_thread(
            price_db.get_virtual_inventory, status="selling"
        )
        virtual_sold = await price_db.run_in_thread(
            price_db.get_virtual_inventory, status="sold"
        )

        # Real DMarket inventory
        real_inventory = []
        real_offers = []
        try:
            real_inventory = (await self.api.get_user_inventory(Config.GAME_ID)).get(
                "objects", []
            )
            real_offers = (await self.api.get_user_offers(Config.GAME_ID)).get(
                "objects", []
            )
        except Exception as e:
            logger.debug(f"Failed to fetch real inventory: {e}")

        return {
            "virtual": {
                "idle": len(virtual_idle),
                "selling": len(virtual_selling),
                "sold": len(virtual_sold),
                "total_value": sum(
                    i["buy_price"] for i in virtual_idle + virtual_selling
                ),
            },
            "real": {
                "inventory": len(real_inventory),
                "active_offers": len(real_offers),
            },
            "items": [
                {
                    "title": i["hash_name"],
                    "buy_price": i["buy_price"],
                    "status": i["status"],
                    "acquired": time.ctime(i["acquired_at"]),
                }
                for i in (virtual_idle + virtual_selling)[:10]
            ],
        }

    async def close(self):
        pass  # Oracle removed — no resources to close
