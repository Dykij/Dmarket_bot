"""Turns a DMarket HTTP answer into data or into an exception."""

from __future__ import annotations

import asyncio
from typing import Any

import aiohttp
import structlog

from src.api.dmarket_api_client.retry_policy import (  # noqa: F401
    _is_mutation,
    _parse_error_body,
    _retry_if_not_processed,
    _retry_on_transient,
)

from .backoff import should_trip
from .exceptions import DMarketResponseError
from .json_codec import _loads
from .rate_limiter import rate_limiter

logger = structlog.get_logger("DMarketAPI")


class _ResponseMixin:
    """Handles the HTTP answer."""

    # Set by DMarketAPIClient.__init__
    BASE_URL: str
    _breaker: Any
    _429_count: int
    _backoff_delay: float
    _backoff_min: float
    _backoff_max: float
    _backoff_up: float
    _backoff_down: float

    async def _handle_response_error(self, response, text: str, path: str):
        if response.status in (401, 403):
            logger.error(
                f"[AUTH] {response.status} from {path} — "
                f"token may be expired or key revoked. "
                f"HALTING all trading. Response: {text[:300]}"
            )
            self._breaker.record_failure(
                aiohttp.ClientResponseError(
                    request_info=response.request_info,
                    history=response.history,
                    status=response.status,
                    message=f"Auth failure: {text}",
                    headers=response.headers,
                )
            )
            dm_code, dm_message, dm_body = _parse_error_body(text)
            raise DMarketResponseError(
                request_info=response.request_info,
                history=response.history,
                status=response.status,
                message=f"Authentication failed ({response.status}): {text}",
                headers=response.headers,
                dm_code=dm_code,
                dm_message=dm_message,
                dm_body=dm_body,
            )
        if response.status == 429:
            self._429_count += 1
            await rate_limiter.record_429(path)
            reset_in = response.headers.get("RateLimit-Reset", "1")
            try:
                parsed_reset = float(reset_in) if reset_in else 0.0
            except (ValueError, TypeError):
                parsed_reset = 0.0
            self._backoff_delay = min(
                self._backoff_max,
                max(self._backoff_delay * self._backoff_up, parsed_reset),
            )
            logger.warning(
                f"[RateLimit] 429 from {self.BASE_URL} "
                f"(reset={reset_in}s, total_429={self._429_count}, "
                f"backoff_delay={self._backoff_delay:.1f}s)"
            )
            logger.debug(
                f"[Backoff] delay={self._backoff_delay:.1f}s "
                f"(min={self._backoff_min}, max={self._backoff_max})"
            )
            await asyncio.sleep(self._backoff_delay)

        if should_trip(response.status):
            self._breaker.record_failure(
                aiohttp.ClientResponseError(
                    request_info=response.request_info,
                    history=response.history,
                    status=response.status,
                    message=f"DMarket API Error: {text}",
                    headers=response.headers,
                )
            )
        dm_code, dm_message, dm_body = _parse_error_body(text)
        raise DMarketResponseError(
            request_info=response.request_info,
            history=response.history,
            status=response.status,
            message=f"DMarket API Error: {text}",
            headers=response.headers,
            dm_code=dm_code,
            dm_message=dm_message,
            dm_body=dm_body,
        )
    
    async def _handle_response_success(self, response_bytes: bytes) -> dict:
        self._breaker.record_success()
        if self._backoff_delay > self._backoff_min:
            self._backoff_delay = max(
                self._backoff_min,
                self._backoff_delay * self._backoff_down,
            )
            logger.debug(
                f"[Backoff] success → delay reduced to {self._backoff_delay:.1f}s"
            )
        if self._429_count > 0:
            self._429_count = max(0, self._429_count - 1)
        await rate_limiter.record_success()
        return _loads(response_bytes)
