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
_FETCH_TIMEOUT_SECONDS = 120  # above the time budget of get_customized_fees_all: hitting it drops what was read

_schedule: FeeSchedule | None = None
_next_refresh_ts: float = 0.0


def set_fee_schedule(schedule: FeeSchedule | None) -> None:
    """Replace the loaded schedule; None means "unknown" and forces the next refresh."""
    global _schedule, _next_refresh_ts
    _schedule = schedule
    _next_refresh_ts = 0.0


def _merge_partial(*, partial: FeeSchedule, old: FeeSchedule, now: float) -> FeeSchedule:
    """`partial` plus the unexpired entries of `old` for the titles that `partial` lacks."""
    kept = {
        title: live
        for title, entries in old.reduced.items()
        if title not in partial.reduced and (live := [e for e in entries if now < e.expires_at])
    }
    return FeeSchedule(
        default_fraction=partial.default_fraction,
        min_amount=partial.min_amount,
        reduced=kept | partial.reduced,
    )


async def refresh_fee_schedule(client: Any, game_id: str) -> None:
    """Reload the fee list when it is due. A failure keeps the old list: its entries expire alone.

    A list marked `complete: False` only updates the old one and is read again after _RETRY_SECONDS.
    A whole list without a single usable title is accepted: the discounts end. If it ended unexpired
    ones, it may be a fault, so it is read again after _RETRY_SECONDS as well.
    An answer without `complete` counts as whole: the backtest client sends none.
    """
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
        loaded = parse_customized_fees(raw)
    except Exception as e:
        logger.warning(
            f"[FEES] customized-fees not loaded ({type(e).__name__}: {e}); "
            f"titles without a known fee cost {UNKNOWN_FEE_RATE:.0%}"
        )
        return
    if not raw.get("complete", True):
        titles_read = len(loaded.reduced)
        _schedule = _merge_partial(partial=loaded, old=_schedule, now=now) if _schedule is not None else loaded
        logger.warning(
            f"[FEES] partial list: default {_schedule.default_fraction:.1%}, {titles_read} titles read, "
            f"{len(_schedule.reduced) - titles_read} kept from the old list; next read in {_RETRY_SECONDS} s"
        )
        return
    old_entries = [e for entries in _schedule.reduced.values() for e in entries] if _schedule is not None else []
    _schedule = loaded
    if not loaded.reduced and any(now < e.expires_at for e in old_entries):
        logger.warning(
            f"[FEES] empty list: all reduced fees dropped, default {loaded.default_fraction:.1%} for every title; "
            f"next read in {_RETRY_SECONDS} s"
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
