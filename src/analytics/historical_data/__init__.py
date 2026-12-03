"""
historical_data — price data models used by the backtester.

Public API:
    PricePoint   — single observation (dataclass)
    PriceHistory — bundle of PricePoints with computed properties

Ранее: this package also had an API collector with a TTL cache and two
API source functions; removed 2026-12-03 (never instantiated, broken
last-sales parsing). See CHANGELOG.md.
"""

from __future__ import annotations

from .models import PriceHistory, PricePoint

__all__ = [
    "PriceHistory",
    "PricePoint",
]
