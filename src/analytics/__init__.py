"""Analytics module for DMarket trading.

Provides:
- Price data models for the backtester (historical_data.models)
- Backtesting engine for trading strategies
- Performance analysis and reporting
"""

from .backtester import (
    Backtester,
    BacktestResult,
    SimpleArbitrageStrategy,
    TradingStrategy,
)
from .historical_data import PricePoint

__all__ = [
    "BacktestResult",
    "Backtester",
    "PricePoint",
    "SimpleArbitrageStrategy",
    "TradingStrategy",
]
