"""
dmarket_api_client — DMarket Trading API v2 client.

A thin wrapper around the v2 endpoints used by the bot. Composed from
focused mixins:

    core.py     — DMarketAPIClient lifecycle + request pipeline
    market.py   — Market data (scans, aggregated prices, last sales)
    account.py  — Balance, inventory, transactions
    offers.py   — Sell-side offers (single, batch, v2)
    targets.py  — Instant purchase of offers
    user_targets.py — Own buy orders; not used by the trading loop
    buy_orders.py — Which buy orders of a title accept any copy
    fees.py     — Fee lookups (single + bulk, with 12h cache)
    exceptions.py — SecurityViolation
"""

from __future__ import annotations

import structlog

from src.utils.logging_setup import route_structlog_to_logging

from .account import _AccountMixin
from .core import DMarketAPIClient
from .exceptions import SecurityViolation
from .fees import _FeesMixin
from .market import _MarketMixin
from .offers import _OffersMixin
from .targets import _TargetsMixin
from .user_targets import _UserTargetsMixin

# Here, because every process that holds the keys imports the client. The panel has set up its own.
if not structlog.is_configured():
    route_structlog_to_logging()

__all__ = [
    "DMarketAPIClient",
    "SecurityViolation",
    # Mixins (exposed for advanced use / testing)
    "_MarketMixin",
    "_AccountMixin",
    "_OffersMixin",
    "_TargetsMixin",
    "_UserTargetsMixin",
    "_FeesMixin",
]
