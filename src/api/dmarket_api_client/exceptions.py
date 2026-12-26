"""
exceptions.py — Exceptions raised by the DMarket API client.
"""

from __future__ import annotations

from typing import Any

import aiohttp
from tenacity import RetryError


class SecurityViolation(Exception):
    """Raised when request parameters violate safety allowlists."""

    pass


class DMarketResponseError(aiohttp.ClientResponseError):
    """HTTP error response from DMarket API with parsed JSON body fields."""

    def __init__(
        self,
        *args: Any,
        dm_code: str | None = None,
        dm_message: str | None = None,
        dm_body: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        self.dm_code = dm_code
        self.dm_message = dm_message
        self.dm_body = {} if dm_body is None else dm_body


def error_brief(error: BaseException) -> str:
    """Type and HTTP status for the log. The text is left out: it holds the answer of DMarket."""
    if isinstance(error, RetryError):  # hides the error of the last attempt
        error = error.last_attempt.exception() or error
    status = getattr(error, "status", None)
    return f"{type(error).__name__}, HTTP {status}" if status else type(error).__name__
