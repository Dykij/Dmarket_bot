"""Minimum list price and parsing of DMarket batch-listing answers."""

from __future__ import annotations

import asyncio
import json
import logging

try:
    import msgspec
except ImportError:
    msgspec = None  # type: ignore[assignment]

import aiohttp
from tenacity import RetryError

from src.api.dmarket_api_client.backoff import CircuitOpenError
from src.config import Config  # noqa: F401

logger = logging.getLogger("SnipingBot")

def _min_list_price(buy_price: float, margin_pct: float, fee_rate: float) -> float:
    """Lowest list price that still nets ``margin_pct`` on ``buy_price`` AFTER the sell fee.

    The fee is charged on the sale price, so the price must be divided by
    (1 - fee), not multiplied by (1 + margin + fee):
        net = price * (1 - fee) >= buy_price * (1 + margin)
    Same formula as resale_pipeline.py (min_sell_for_profit).
    A fee outside [0, 1) is invalid: return +inf so the caller skips the item.
    """
    if not (0.0 <= fee_rate < 1.0):
        return float("inf")
    return buy_price * (1.0 + margin_pct / 100.0) / (1.0 - fee_rate)


def _parse_batch_create_results(resp: dict) -> tuple[dict[str, str], dict[str, str]]:
    """Parse DMarket v2 offers:batchCreate response by assetId.

    Returns:
        (success_map, failed_map)
        success_map: {assetId: offerId}
        failed_map: {assetId: error_message}
    """
    success_map: dict[str, str] = {}
    failed_map: dict[str, str] = {}
    if not isinstance(resp, dict):
        return success_map, failed_map

    # 1. Parse failed[] reasons first (mandatory handling per П.7)
    failed_items = resp.get("failed")
    if isinstance(failed_items, list):
        for fail in failed_items:
            if isinstance(fail, dict):
                raw_aid = fail.get("assetId") or fail.get("asset_id")
                if raw_aid is not None and str(raw_aid).strip():
                    aid = str(raw_aid).strip()
                    err = fail.get("message") or fail.get("code") or fail.get("reasonCode") or "listing failed"
                    failed_map[aid] = str(err)

    # 2. Parse successful offers[] by assetId
    raw_offers = resp.get("offers") or resp.get("Items") or resp.get("items")
    if isinstance(raw_offers, list):
        for item in raw_offers:
            if isinstance(item, dict):
                raw_aid = item.get("assetId") or item.get("asset_id")
                raw_oid = item.get("id") or item.get("offerId") or item.get("OfferID")
                if raw_aid is not None and raw_oid is not None:
                    aid = str(raw_aid).strip()
                    oid = str(raw_oid).strip()
                    if aid and oid and aid not in failed_map:
                        success_map[aid] = oid

    return success_map, failed_map


# Specification: DMarket v2.0.0 batchCreate response {offers: [...], failed: [...]}
# reasonCode: "UNAVAILABLE — временный сбой, единственный, который стоит повторить
# как есть (code = Internal); любое другое значение снова даст отказ, пока что-то не изменится."
_TRANSIENT_FAIL_CODES: frozenset[str] = frozenset({"internal", "unavailable"})


def _transient_failed_ids(resp: dict) -> set[str]:
    """Return assetIds from failed[] with transient/retryable codes (Internal / UNAVAILABLE)."""
    if not isinstance(resp, dict):
        return set()
    failed = resp.get("failed")
    if not isinstance(failed, list):
        return set()
    transient_ids: set[str] = set()
    for item in failed:
        if isinstance(item, dict):
            raw_aid = item.get("assetId") or item.get("asset_id")
            if raw_aid is not None and str(raw_aid).strip():
                code = str(item.get("code") or "").strip().lower()
                reason = str(item.get("reasonCode") or "").strip().lower()
                if code in _TRANSIENT_FAIL_CODES or reason in _TRANSIENT_FAIL_CODES:
                    transient_ids.add(str(raw_aid).strip())
    return transient_ids


def _is_unknown_outcome(exc: BaseException) -> bool:
    """True if the mutating request failed transiently or left the outcome unknown.

    (Timeout, connection error, response payload aborted / ClientPayloadError,
    unparseable response / json.JSONDecodeError or msgspec.DecodeError, 5xx, 429 rate limit,
    2xx non-200 status, tenacity retry exhausted; CircuitOpenError: request
    not sent, items remain idle for next cycle retry).
    - aiohttp.ClientPayloadError / json.JSONDecodeError / msgspec.DecodeError: тело ответа
      оборвано или не разобрано после обработки запроса сервером (msgspec.DecodeError —
      боевой декодер core.py:23-46).
    - 200 <= status < 300 (2xx != 200): запрос обработан сервером, но клиент
      трактует не-200 статус как ошибку.
    HTTP 4xx (except 429) or other errors mean definite rejection or invalid input.
    """
    if isinstance(
        exc,
        (
            asyncio.TimeoutError,
            TimeoutError,
            aiohttp.ClientConnectionError,
            aiohttp.ClientPayloadError,
            json.JSONDecodeError,
            RetryError,
            CircuitOpenError,
        ),
    ):
        return True
    if msgspec is not None and isinstance(exc, msgspec.DecodeError):
        return True
    if isinstance(exc, aiohttp.ClientResponseError):
        return exc.status >= 500 or exc.status == 429 or (200 <= exc.status < 300)
    return False
