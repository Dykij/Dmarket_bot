"""State of one trading cycle, passed between its stages."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger("SnipingBot")


@dataclass
class CycleContext:
    """Shared state passed between pipeline stages.

    Money is in USD. current_balance is all the cash, effective_balance is the same without
    BALANCE_RESERVE_USD. current_margin is a fraction, not percent.
    """
    game_id: str = ""
    current_balance: float = 0.0
    effective_balance: float = 0.0
    # Cash + open inventory at cost; None if it could not be read (legacy risk input).
    current_equity: float | None = None
    dynamic_max_price: float = 0.0
    agg_prices: dict[str, Any] = field(default_factory=dict)
    items: list[dict[str, Any]] = field(default_factory=list)
    price_range_ids: set[str] = field(default_factory=set)  # offers of the price-range scan
    current_margin: float = 0.0
    instant_buys: list[dict[str, Any]] = field(default_factory=list)
    is_fresh_cycle: bool = False
    cursor_key: str = ""
    # v15.2: Triple balance tracking
    balance_before: float = 0.0      # Balance before cycle starts
    balance_during: float = 0.0      # Balance before each buy (re-checked)
    balance_after: float = 0.0       # Balance after all sells complete
    total_spent: float = 0.0         # Total USD spent this cycle
    total_earned: float = 0.0        # Total USD earned this cycle (from sells)
