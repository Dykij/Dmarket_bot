"""Which failed DMarket requests may be repeated, and how the error body is read."""

from __future__ import annotations

import asyncio
from typing import Any

import aiohttp
import structlog

from .json_codec import _loads

# POST endpoints that only READ (safe to retry like a GET).
_READ_ONLY_POST_PATHS = ("/marketplace-api/v1/aggregated-prices",)
_MUTATING_METHODS = ("POST", "PUT", "PATCH", "DELETE")

logger = structlog.get_logger("DMarketAPI")


def _parse_error_body(text: str) -> tuple[str | None, str | None, dict[str, Any]]:
    """Parse DMarket JSON error body into (dm_code, dm_message, dm_body)."""
    try:
        parsed = _loads(text)
    except Exception:
        return None, None, {}
    if not isinstance(parsed, dict):
        return None, None, {}
    # Spec marketplaceErrorDetails (and real 401 bodies) use capitalised Code/Message;
    # lowercase keys win when both are present.
    raw_code = parsed["code"] if "code" in parsed else parsed.get("Code")
    if isinstance(raw_code, str):
        dm_code: str | None = raw_code
    elif isinstance(raw_code, int) and not isinstance(raw_code, bool):
        dm_code = str(raw_code)
    else:
        dm_code = None
    raw_msg = parsed["message"] if "message" in parsed else parsed.get("Message")
    dm_message = raw_msg if isinstance(raw_msg, str) else None
    return dm_code, dm_message, parsed


def _retry_on_transient(exc: BaseException) -> bool:
    """Retry only on transient errors: timeouts, connection errors, a cut-off body, and 5xx.

    Non-retryable: 400, 401, 403, 404, 422 (client errors — won't succeed on retry).
    """
    # ClientPayloadError is not a ClientConnectionError (aiohttp docs, hierarchy of exceptions)
    if isinstance(exc, (asyncio.TimeoutError, aiohttp.ClientConnectionError, aiohttp.ClientPayloadError)):
        return True
    if isinstance(exc, aiohttp.ClientResponseError):
        # Retry on 5xx server errors and 429 Too Many Requests
        return exc.status >= 500 or exc.status == 429
    return False


def _is_mutation(method: str, path: str) -> bool:
    """True for requests that change state (buy, list, reprice, cancel, targets)."""
    return method.upper() in _MUTATING_METHODS and not any(
        path.startswith(p) for p in _READ_ONLY_POST_PATHS
    )


def _retry_if_not_processed(exc: BaseException) -> bool:
    """Retry predicate for MUTATIONS: only when the server certainly did NOT
    process the request. A timeout, a dropped connection or a 5xx may hide a
    request that went through (the API documents no idempotency key), so those
    are surfaced to the caller, who must reconcile by reading state.

    - HTTP 429: rejected by the rate limiter before processing.
    - ClientConnectorError: the connection was never established.
    """
    if isinstance(exc, aiohttp.ClientConnectorError):
        return True
    if isinstance(exc, aiohttp.ClientResponseError):
        return exc.status == 429
    return False
