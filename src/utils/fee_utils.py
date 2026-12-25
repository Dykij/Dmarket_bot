"""
fee_utils.py — the only source of the DMarket sell fee for every P&L calculation.

The fee comes from GET /exchange/v1/customized-fees: `reducedFees` lists the titles with a lower
fee (price range and expiry per title), every other title pays `defaultFee`.

A title outside the list, or any title while the list is not loaded, costs UNKNOWN_FEE_RATE:
- https://dmarket.com/blog/understanding-fees-on-dmarket/ — "Usually, the fee for selling your
  CS2 skin(s) is equal to 2%, but for the low-priced items / low liquidity items it can be 10%";
- live read 2026-11-28 (commit 26f48437): `defaultFee` 0.1, `reducedFees` 0.02.

Config.FEE_RATE (5%) has no DMarket source and is not used for decisions.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from src.config import Config
from src.utils import clock
from src.utils.fee_schedule import FeeSchedule, parse_customized_fees
from src.utils.units import usd_to_cents

logger = logging.getLogger("FeeUtils")

UNKNOWN_FEE_RATE = 0.10

_REFRESH_SECONDS = 6 * 3600  # DMarket publishes a new list every day
_RETRY_SECONDS = 600
_FETCH_TIMEOUT_SECONDS = 120  # the list is paged by 20 titles

_schedule: FeeSchedule | None = None
_next_refresh_ts: float = 0.0


def set_fee_schedule(schedule: FeeSchedule | None) -> None:
    """Replace the loaded schedule; None means "unknown" and forces the next refresh."""
    global _schedule, _next_refresh_ts
    _schedule = schedule
    _next_refresh_ts = 0.0


async def refresh_fee_schedule(client: Any, game_id: str) -> None:
    """Reload the fee list when it is due. A failure keeps the old list: its entries expire alone."""
    global _schedule, _next_refresh_ts
    now = clock.now_ts()
    if now < _next_refresh_ts:
        return
    _next_refresh_ts = now + _RETRY_SECONDS
    try:
        raw = await asyncio.wait_for(
            client.get_customized_fees_all(game_id), timeout=_FETCH_TIMEOUT_SECONDS
        )
        if not isinstance(raw, dict) or not raw.get("defaultFee"):
            raise ValueError("customized-fees answer has no defaultFee")
        _schedule = parse_customized_fees(raw)
    except Exception as e:
        logger.warning(
            f"[FEES] customized-fees not loaded ({type(e).__name__}: {e}); "
            f"titles without a known fee cost {UNKNOWN_FEE_RATE:.0%}"
        )
        return
    _next_refresh_ts = now + _REFRESH_SECONDS
    logger.info(
        f"[FEES] loaded: default {_schedule.default_fraction:.1%}, "
        f"{len(_schedule.reduced)} titles with a reduced fee"
    )


def fees_loaded() -> bool:
    """False until the trading loop has read the list: every title then costs UNKNOWN_FEE_RATE."""
    return _schedule is not None


def sale_time_after_lock() -> float:
    """Earliest time an item bought now can be sold: a reduced fee must still be valid then."""
    return clock.now_ts() + Config.TRADE_LOCK_HOURS * 3600


def get_sell_fee_rate(title: str = "", price: float = 0.0, at: float | None = None) -> float:
    """Sell fee (0.02 = 2%) for `title` sold at `price` USD at unix time `at` (default: now).

    UNKNOWN_FEE_RATE while the fee list is not loaded. To judge a purchase pass
    at=sale_time_after_lock(): a reduced fee valid now may end before the item can be sold.
    """
    if _schedule is None:
        return UNKNOWN_FEE_RATE
    when = clock.now_ts() if at is None else at
    fee = _schedule.fee_fraction(title, usd_to_cents(price), int(when))
    return fee if 0 < fee < 1 else UNKNOWN_FEE_RATE


def get_total_fee_rate(title: str = "", price: float = 0.0, at: float | None = None) -> float:
    """Sell fee plus the withdrawal fee."""
    return get_sell_fee_rate(title, price, at) + Config.WITHDRAWAL_FEE_RATE
