"""What the DMarket answer to offers-buy says about each offer."""

from __future__ import annotations

import logging
from typing import Any

from src.utils import clock

logger = logging.getLogger("SnipingBot")


class _BuyResponseMixin:
    """Parses the offers-buy answer."""

    # Set by SnipingLoop.__init__
    _failed_offer_ids: Any
    _failure_counts: Any
    _permanent_failures: Any

    def _parse_buy_response(
        self,
        buy_response: Any,
        verified_buys: list[dict[str, Any]],
    ) -> tuple[set[str], list[dict[str, Any]]]:
        """Parse the buy response to extract successful offers and acquired items.

        TxPending is not final but is handled like TxSuccess; the inventory sync closes a buy that
        never arrives. Bought = started or success in `dmOffersStatus`; without that field every
        offer of the request. Nothing is bought if the status is TxFailed or empty.
        """
        successful_offer_ids = set()
        bought_items: list[dict[str, Any]] = []
        if isinstance(buy_response, dict):
            status = buy_response.get("status", "")
            # Spec v2.0.0 OfferBuyResponse: status TxPending|TxSuccess|TxFailed,
            # orderId, txId; no item ids. Reporting only: the success/failure
            # rule below is unchanged.
            order_id = buy_response.get("orderId", "")
            tx_id = buy_response.get("txId", "")
            if status and status not in ("TxPending", "TxSuccess", "TxFailed"):
                logger.warning(
                    f"Buy response with unrecognized status {status!r} "
                    f"(orderId={order_id!r} txId={tx_id!r}); legacy rule applied"
                )
            elif status == "TxPending":
                logger.info(
                    f"Buy TxPending (not final yet): orderId={order_id!r} "
                    f"txId={tx_id!r}; recorded locally, inventory sync confirms"
                )
            for key in ("Items", "items", "AcquiredItems"):
                raw = buy_response.get(key)
                if isinstance(raw, list):
                    for it in raw:
                        if isinstance(it, dict) and (it.get("offerId") or it.get("itemId")):
                            bought_items.append({
                                "itemId": str(it.get("offerId", "") or it.get("itemId", "")),
                                "title": it.get("title", ""),
                                "offerId": it.get("offerId", ""),
                            })
                    if bought_items:
                        break
            if status and status != "TxFailed":
                dm_offers_status = buy_response.get("dmOffersStatus", {}) or {}
                if dm_offers_status:
                    for offer_id, info in dm_offers_status.items():
                        if info.get("started") or info.get("success"):
                            for item_data in verified_buys:
                                if item_data["buy_offer"].get("offerId") == offer_id:
                                    successful_offer_ids.add(offer_id)
                                    break
                else:
                    if status != "TxFailed":
                        logger.warning(
                            f"Buy response without dmOffersStatus (status={status!r} "
                            f"orderId={order_id!r}); assuming all {len(verified_buys)} "
                            f"offer(s) of the request started"
                        )
                        successful_offer_ids = {
                            item_data["buy_offer"]["offerId"] for item_data in verified_buys
                        }
            else:
                fail_reason = buy_response.get("dmOffersFailReason", {}) or {}
                if fail_reason:
                    failed_code = fail_reason.get("code", "unknown")
                    # Spec v2.0.0 .dmOffersFailReason has only `code`; per-offer outcome is
                    # dmOffersStatus[offerId].started (docs.dmarket.com/v1/swagger.html,
                    # fetched 2026-12-10). Legacy `offerId` in the fail reason is kept first.
                    legacy_offer_id = fail_reason.get("offerId", "")
                    if legacy_offer_id:
                        failed_offer_ids = [legacy_offer_id]
                    else:
                        _statuses = buy_response.get("dmOffersStatus", {}) or {}
                        failed_offer_ids = [
                            oid for oid, info in _statuses.items()
                            if isinstance(info, dict) and info.get("started") is False
                        ]
                        # The spec does not say whether TxFailed is atomic: if every offer of a
                        # multi-offer request is started:false, the missing one is unknown —
                        # blacklist nothing rather than every offer of the batch.
                        if len(_statuses) > 1 and len(failed_offer_ids) == len(_statuses):
                            failed_offer_ids = []
                        if not failed_offer_ids and not _statuses and len(verified_buys) == 1:
                            _only = verified_buys[0].get("buy_offer", {}).get("offerId", "")
                            failed_offer_ids = [_only] if _only else []
                    if not failed_offer_ids:
                        failed_offer_ids = [""]
                else:
                    failed_code = ""
                    failed_offer_ids = []
                    if status == "TxFailed":
                        logger.warning(f"Buy TxFailed: {buy_response}")
                for failed_offer_id in failed_offer_ids:
                    logger.warning(
                        f"Buy failed: {failed_code} "
                        f"for {failed_offer_id[:12]}..."
                    )
                    if failed_code == "OfferNotFound" and failed_offer_id and hasattr(self, "_failed_offer_ids"):
                        self._failed_offer_ids[failed_offer_id] = clock.monotonic_ts()
                        counts: dict[str, int] = self._failure_counts
                        counts[failed_offer_id] = counts.get(failed_offer_id, 0) + 1
                        if counts[failed_offer_id] >= 3:
                            if hasattr(self, "_permanent_failures"):
                                self._permanent_failures.add(failed_offer_id)
                            self._failed_offer_ids.pop(failed_offer_id, None)
                            logger.warning(
                                f"[STALE] Permanently blacklisted offer "
                                f"{failed_offer_id[:12]}... (3 failures)"
                            )
                        else:
                            logger.info(
                                f"[STALE] Blacklisted offer {failed_offer_id[:12]}... "
                                f"(total blacklisted: {len(self._failed_offer_ids)})"
                            )
            logger.info(
                f"Buy response: status={status} orderId={order_id!r} txId={tx_id!r} "
                f"successful={len(successful_offer_ids)}/{len(verified_buys)} "
                f"bought_items={len(bought_items)}"
            )
        return successful_offer_ids, bought_items
