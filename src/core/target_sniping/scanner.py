"""
scanner.py — Parallel listing fetcher + float/phase secondary scan.

Mixin with the marketplace scanning helpers used by the sniping loop.
Mixed into `SnipingLoop` (see `core.py`).
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from src.config import Config
from src.core.target_sniping.item_utils import can_buy_and_resell, get_item_title, usable_offers
from src.core.target_sniping.underpriced import fetch_low_fee_titles
from src.utils.units import cents_to_usd, usd_to_cents

logger = logging.getLogger("SnipingBot")

# Without an explicit order the spec does not say which offers a page holds
CHEAPEST_FIRST = {"orderBy": "price", "orderDir": "asc"}


class _ScannerMixin:
    """Parallel cheapest-listing fetcher + float/phase secondary scan."""

    # These attributes are set on the instance by SnipingLoop.__init__
    client: Any  # DMarketAPIClient

    async def _fetch_cheapest_listings(
        self, game_id: str, titles: list[str]
    ) -> list[dict[str, Any]]:
        """
        v12.3: For each top-traded title, fetch the N cheapest DMarket
        listings and return a list of buy candidates (one per title: the
        cheapest listing available).

        This replaces the v12.0 page-of-100-listings scan, which was
        dominated by overpriced listings (a single page contains random
        listings, not necessarily the cheapest). With the agg-prices-first
        approach, we know which items are interesting (high market
        activity, wide bid-ask spread) and then find the actual cheapest
        listing for each.

        Returns: list of listing dicts (same shape as
        get_market_items_v2["objects"]), ready for the existing per-item
        filter.
        """
        if not titles:
            return []

        # Parallel fetch: DMarket market-items endpoint has 10 RPS limit.
        # Cap concurrency to 2 with 400ms pacing = ~5 RPS (safe margin).
        sem = asyncio.Semaphore(2)

        async def _fetch_one(title: str) -> list[dict[str, Any]]:
            async with sem:
                try:
                    resp = await self.client.get_market_items_v2(
                        game_id,
                        limit=Config.LISTINGS_FETCH_LIMIT,
                        title=title,
                        **CHEAPEST_FIRST,
                    )
                    # Pacing: 400ms between requests = 2.5 RPS per semaphore slot
                    # With 2 slots = 5 RPS total (50% of DMarket limit)
                    await asyncio.sleep(0.4)
                    return usable_offers(resp, title)
                except Exception as e:
                    logger.debug(f"Listing fetch failed for {title!r}: {e}")
                    return []

        results = await asyncio.gather(
            *[_fetch_one(t) for t in titles], return_exceptions=True
        )
        results = [r if not isinstance(r, Exception) else [] for r in results]

        # Pick the cheapest listing per title. If multiple titles return
        # the same listing object (rare), dedupe.
        cheapest: list[dict[str, Any]] = []
        seen_ids = set()
        for title, listings in zip(titles, results, strict=False):
            if not listings:
                continue
            sorted_by_price = sorted(
                listings,
                key=lambda x: (
                    int(x.get("priceCents", 0))
                    or int(x.get("price", {}).get("USD", 0))
                ),
            )
            for cand in sorted_by_price:
                # v2 uses "offerId", v1 uses "itemId"
                item_id = cand.get("offerId", "") or cand.get("itemId", "")
                if not item_id or item_id in seen_ids:
                    continue
                seen_ids.add(item_id)
                cheapest.append(cand)
                break  # only need the cheapest per title

            # v14.0: Save all listings for DOM gap analysis in resale
            if not hasattr(self, '_dom_cache'):
                self._dom_cache: dict[str, list[dict[str, Any]]] = {}
            self._dom_cache[title] = sorted_by_price
            # v14.7: Prune stale entries — keep only last N titles (FIFO cap)
            if len(self._dom_cache) > Config.AGG_SCAN_TOP_N * 3:
                oldest = next(iter(self._dom_cache))
                del self._dom_cache[oldest]

        logger.info(
            f"[{Config.BOT_VERSION} SCAN] top_titles={len(titles)} "
            f"fetched_listings={sum(len(r) for r in results)} "
            f"buy_candidates={len(cheapest)}"
        )
        return cheapest

    async def _fetch_price_range_listings(
        self,
        game_id: str,
        min_usd: float = 0.50,
        max_usd: float = 5.00,
        max_pages: int = 10,
        max_titles: int = 100,
    ) -> list[dict[str, Any]]:
        """
        v14.8: Wide-net scan for items in a specific price bucket.

        Uses get_market_items_v2(priceFrom, priceTo) to discover listings
        that never appear in the top-N volume scan. Returns the cheapest
        listing per unique title, capped at max_titles.

        Pagination: DMarket API v2 uses cursor-based pagination.
        Response returns "cursor" field for next page (or empty/None if last page).
        """
        if min_usd >= max_usd or max_pages <= 0 or max_titles <= 0:
            return []

        price_from_cents = usd_to_cents(min_usd)  # int(0.29 * 100) is 28
        price_to_cents = usd_to_cents(max_usd)

        all_listings: list[dict[str, Any]] = []
        cursor: str | None = None
        pages = 0
        api_total = 0  # total count from API response (if available)
        sem = asyncio.Semaphore(2)  # 2 concurrent, 400ms pacing = 5 RPS

        async def _page(next_cursor: str | None) -> dict[str, Any]:
            """Fetch one page. next_cursor passed explicitly (no closure fragility)."""
            async with sem:
                try:
                    params: dict[str, Any] = {
                        "limit": 100,
                        "priceFrom": str(price_from_cents),
                        "priceTo": str(price_to_cents),
                    }
                    if next_cursor:
                        params["cursor"] = next_cursor
                    resp = await self.client.get_market_items_v2(
                        game_id, **params
                    )
                    await asyncio.sleep(0.4)  # 400ms pacing
                    return resp
                except Exception as e:
                    logger.debug(f"[PRICE-RANGE] page fetch failed: {e}")
                    return {}

        while pages < max_pages:
            pages += 1
            resp = await _page(cursor)
            # DMarket v2 returns "objects" (legacy) or "items" (v2)
            items = resp.get("objects", resp.get("items", []))
            if not items:
                break
            all_listings.extend(items)
            cursor = resp.get("cursor", "")
            # Track API-reported total (if present)
            if "total" in resp:
                api_total = int(resp["total"])
            logger.debug(
                f"[PRICE-RANGE] page={pages} fetched={len(items)} "
                f"total={len(all_listings)}/{api_total or '?'} "
                f"has_cursor={bool(cursor)} "
                f"remaining_pages={max_pages - pages}"
            )
            if not cursor:
                break
            # Stop early if we already have enough unique titles
            if len({get_item_title(it) for it in all_listings}) >= max_titles * 2:
                break

        # Pick cheapest listing per unique title
        by_title: dict[str, dict[str, Any]] = {}
        for it in all_listings:
            title =get_item_title(it)
            if not title or not can_buy_and_resell(it):
                continue
            # v2 uses "priceCents" (int), v1 uses "price.USD" (string cents)
            price_cents = int(
                it.get("priceCents", 0)
                or it.get("price", {}).get("USD", 0)
            )
            price = cents_to_usd(price_cents)
            if not (min_usd <= price <= max_usd):
                continue
            if title not in by_title:
                by_title[title] = it
            else:
                existing = by_title[title]
                existing_cents = int(
                    existing.get("priceCents", 0)
                    or existing.get("price", {}).get("USD", 0)
                )
                if price_cents < existing_cents:
                    by_title[title] = it

        # Keep only max_titles cheapest (so we don't blow up oracle quota)
        sorted_items = sorted(
            by_title.values(),
            key=lambda x: (
                int(x.get("priceCents", 0))
                or int(x.get("price", {}).get("USD", 0))
            ),
        )[:max_titles]

        logger.info(
            f"[{Config.BOT_VERSION} PRICE-RANGE] bucket=${min_usd:.2f}-${max_usd:.2f} "
            f"pages={pages} listings={len(all_listings)} "
            f"unique={len(by_title)} selected={len(sorted_items)}"
        )
        return sorted_items

    async def _fetch_low_fee_listings(
        self,
        game_id: str,
        max_titles: int = 100,
    ) -> list[dict[str, Any]]:
        """
        v14.8.1: Fetch DMarket low-fee items and return their cheapest listings.

        Low-fee items have reduced DMarket sell commission (often 2% instead
        of 5-10%), which improves net margin on flip trades.
        """
        if not Config.LOW_FEE_ITEMS_SCAN_ENABLED:
            return []

        low_fee_map = await fetch_low_fee_titles(self.client, game_id)
        if not low_fee_map:
            return []

        titles = list(low_fee_map.keys())[:max_titles]
        sem = asyncio.Semaphore(2)  # 2 concurrent, 400ms pacing = 5 RPS

        async def _fetch_one(title: str) -> list[dict[str, Any]]:
            async with sem:
                try:
                    resp = await self.client.get_market_items_v2(
                        game_id,
                        limit=Config.LISTINGS_FETCH_LIMIT,
                        title=title,
                        **CHEAPEST_FIRST,
                    )
                    await asyncio.sleep(0.4)  # 400ms pacing
                    return usable_offers(resp, title)
                except Exception as e:
                    logger.debug(f"Low-fee listing fetch failed for {title!r}: {e}")
                    return []

        results = await asyncio.gather(
            *[_fetch_one(t) for t in titles], return_exceptions=True
        )
        results = [r if not isinstance(r, Exception) else [] for r in results]
        cheapest: list[dict[str, Any]] = []
        seen_ids = set()
        for title, listings in zip(titles, results, strict=False):
            if not listings:
                continue
            sorted_by_price = sorted(
                listings,
                key=lambda x: (
                    int(x.get("priceCents", 0))
                    or int(x.get("price", {}).get("USD", 0))
                ),
            )
            for cand in sorted_by_price:
                item_id = cand.get("offerId", "") or cand.get("itemId", "")
                if not item_id or item_id in seen_ids:
                    continue
                seen_ids.add(item_id)
                cheapest.append(cand)
                break

        logger.info(
            f"[{Config.BOT_VERSION} LOW-FEE] titles={len(titles)} "
            f"candidates={len(cheapest)}"
        )
        return cheapest

    async def _fetch_float_filtered_listings(
        self, game_id: str, top_titles: list[str]
    ) -> list[dict[str, Any]]:
        """
        v14.0: Secondary scan for low-float and rare-phase items that may
        be listed at general market price without float/phase premium.

        Uses DMarket treeFilters to find:
        - FN-0..FN-3 and MW-0..MW-1 (low-float, near-perfect wear)
        - Doppler Ruby/Sapphire/Black Pearl/Emerald phases

        Only runs on items matching high-value patterns (knives, Doppler, etc.)
        to avoid wasting API calls on $0.10 consumer-grade skins.
        """
        # Multi-value filters repeat the key with "[]" (spec v2.0.0, treeFilters)
        FLOAT_FILTER = ",".join(
            f"floatPart[]={part}" for part in ("FN-0", "FN-1", "FN-2", "FN-3", "MW-0", "MW-1")
        )
        PHASE_FILTERS = {
            "ruby": "phase=ruby",
            "sapphire": "phase=sapphire",
            "black-pearl": "phase=black-pearl",
            "emerald": "phase=emerald",
        }
        HIGH_VALUE_PATTERNS = [
            "Doppler", "Gamma Doppler", "Fade", "Marble Fade",
            "Crimson Web", "Case Hardened", "Emerald",
            "Lore", "Howl", "Medusa", "Hydroponic",
            "Poseidon", "Fire Serpent", "Dragon Lore",
        ]

        def _is_high_value(title: str) -> bool:
            if "★" in title:
                return True
            return any(p in title for p in HIGH_VALUE_PATTERNS)

        candidates: list[dict[str, Any]] = []
        calls_made = 0
        max_calls = Config.FLOAT_PHASE_MAX_EXTRA_CALLS

        for title in top_titles:
            if calls_made >= max_calls:
                break
            if not _is_high_value(title):
                continue

            # 1. Low-float filter
            try:
                resp = await self.client.get_market_items_v2(
                    game_id, title=title, limit=10, treeFilters=FLOAT_FILTER, **CHEAPEST_FIRST,
                )
                calls_made += 1
                for obj in usable_offers(resp, title):
                    if obj.get("offerId") or obj.get("itemId"):
                        candidates.append(obj)
            except Exception as e:
                logger.debug(f"[v14.0 FLOAT] Low-float fetch failed for {title!r}: {e}")
                continue

            if calls_made >= max_calls:
                break

            # 2. Doppler rare-phase filters
            if "Doppler" in title or "Gamma Doppler" in title:
                for phase_name, phase_filter in PHASE_FILTERS.items():
                    if calls_made >= max_calls:
                        break
                    try:
                        resp = await self.client.get_market_items_v2(
                            game_id, title=title, limit=5, treeFilters=phase_filter, **CHEAPEST_FIRST,
                        )
                        calls_made += 1
                        for obj in usable_offers(resp, title):
                            if obj.get("offerId") or obj.get("itemId"):
                                candidates.append(obj)
                    except Exception as e:
                        logger.debug(
                            f"[v14.0 FLOAT] Phase filter ({phase_name}) "
                            f"failed for {title!r}: {e}"
                        )
                        continue

        return candidates
