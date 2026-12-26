"""Turns a DMarket HTTP answer into data or into an exception."""

from __future__ import annotations

import aiohttp
import structlog

from src.api.dmarket_api_client.retry_policy import (  # noqa: F401
    _is_mutation,
    _parse_error_body,
    _retry_if_not_processed,
    _retry_on_transient,
)

from .backoff import CircuitBreaker, CircuitState, breaker_group, should_trip
from .exceptions import DMarketResponseError, drop_request_headers
from .json_codec import _loads
from .rate_limiter import rate_limiter

logger = structlog.get_logger("DMarketAPI")


class _ResponseMixin:
    """Handles the HTTP answer."""

    # Set by DMarketAPIClient.__init__
    BASE_URL: str
    _breakers: dict[str, CircuitBreaker]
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
                f"token may be expired or key revoked. Response: {text[:300]}"
            )
            auth_error = aiohttp.ClientResponseError(
                request_info=response.request_info,
                history=response.history,
                status=response.status,
                message=f"Auth failure: {text}",
                headers=response.headers,
            )
            drop_request_headers(auth_error)
            # A rejected key concerns every group. A group that is already OPEN is left alone:
            # failures of other endpoints would postpone its probe forever. A refusal of public
            # data says nothing about the key: the balance, asked every cycle, does.
            group = breaker_group(path)
            own = self._breakers[group]
            about_key = group in ("trade", "account")
            for breaker in self._breakers.values():
                if breaker is own or (about_key and breaker.state != CircuitState.OPEN):
                    breaker.record_failure(auth_error)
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
            # The wait itself is in _retry_wait: sleeping here would hold a request slot

        if should_trip(response.status):
            api_error = aiohttp.ClientResponseError(
                request_info=response.request_info,
                history=response.history,
                status=response.status,
                message=f"DMarket API Error: {text}",
                headers=response.headers,
            )
            drop_request_headers(api_error)
            self._breakers[breaker_group(path)].record_failure(api_error)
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
    
    async def _handle_response_success(self, response_bytes: bytes, path: str) -> dict:
        breaker = self._breakers[breaker_group(path)]
        try:
            answer = _loads(response_bytes)
        except ValueError as e:
            # A maintenance or protection page with status 200: DMarket is not answering.
            # The decode error goes up as is: after a buy or a listing it means "outcome unknown".
            logger.warning(f"[DMarket] {path} answered 200 without JSON: {response_bytes[:200]!r}")
            breaker.record_failure(e)
            raise
        breaker.record_success()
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
        return answer
