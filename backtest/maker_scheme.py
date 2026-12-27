"""Backtest of the scheme "buy with a target, sell from the showcase" on real trades.

Quotes come from the collector snapshots, fills from the `last-sales` history of DMarket:
a `Target` trade is a sale into a target, an `Offer` trade is a purchase from the showcase.

Our place in the queue is unknown, so every result is computed twice:
- careful: the second suitable trade fills us, ties go to the others, and a purchase far above our
  price does not count (the buyer paid for a float or stickers that our item does not have);
- optimistic: the first trade at our price or better fills us.
Careful is not a lower bound: other buyers do not react to our target, and the `seen` counter of
suitable trades survives the daily re-placement, as if we kept our place in the queue.

The bot cannot place targets yet; nothing here is used by the trading code.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

DAY = 86400
TICK = 0.01

Array = NDArray[np.float64]
# (title, price, known_at, sold_at) -> sell fee, by the fee list a bot has at known_at
FeeOf = Callable[[str, float, float, float], float]


@dataclass(frozen=True)
class Rules:
    """Threshold is the expected return after the fee if both prices stay where they are."""

    threshold: float
    careful: bool
    fee: float | FeeOf = 0.10
    wait_days: int = 3  # a target is placed again every day at the new best target + 1c
    lock_days: int = 7  # the bought item cannot be listed
    sell_days: int = 14  # then the rest is valued at the best target
    payout_days: int = 7  # the money of a sale is held
    max_loss: float = 0.15
    min_price: float = 0.50
    max_price: float = 20.0
    premium: float = 0.05  # careful only: purchases above our price by more than this are ignored
    # Descriptive only (never a verdict): the counter of suitable trades starts again at each daily
    # re-pricing, as if the order lost its place in the queue. Off by default.
    reset_seen_on_repricing: bool = False

    def fee_at(self, title: str, price: float, known_at: float, sold_at: float) -> float:
        return self.fee(title, price, known_at, sold_at) if callable(self.fee) else self.fee


@dataclass(frozen=True)
class Item:
    """Market of one title; all times are unix seconds in ascending order."""

    title: str
    t: Array
    ask: Array
    bid: Array
    target_t: Array
    target_price: Array
    offer_t: Array
    offer_price: Array


@dataclass(frozen=True)
class Deal:
    title: str
    ordered: float
    bought: float
    closed: float
    paid: float
    received: float
    sold: bool  # False: not sold in time, valued at the best target
    fee: float = 0.0  # sell fee inside `received`
    at_loss_limit: bool = False  # sold at the price of the loss limit, which was above the showcase price

    @property
    def ret(self) -> float:
        return self.received / self.paid - 1


def _fill(times: Array, prices: Array, start: float, end: float, low: float, high: float, nth: int) -> list[float]:
    """Times of the first `nth` trades in (start, end] with low <= price <= high; one per second."""
    i, j = np.searchsorted(times, [start, end], side="right")
    ok = (prices[i:j] >= low - 1e-9) & (prices[i:j] <= high + 1e-9)
    return np.unique(times[i:j][ok])[:nth].tolist()


def _quote(item: Item, when: float) -> tuple[float, float] | None:
    """Ask and bid of the last snapshot at `when`, or None if it is older than a day."""
    i = int(np.searchsorted(item.t, when, side="right")) - 1
    if i < 0 or when - item.t[i] > DAY:
        return None
    return float(item.ask[i]), float(item.bid[i])


def target_price(item: Item, when: float, rules: Rules) -> float | None:
    """Price of our target, or None if the expected return is below the threshold."""
    quote = _quote(item, when)
    if quote is None:
        return None
    ask, bid = quote
    price = bid + TICK
    if price >= ask or not rules.min_price <= price <= rules.max_price:
        return None
    fee = rules.fee_at(item.title, ask - TICK, when, when + rules.lock_days * DAY)
    expected = (ask - TICK) * (1 - fee) / price - 1
    return price if expected >= rules.threshold else None


def _sell(item: Item, paid: float, unlocked: float, rules: Rules) -> tuple[float, float, bool, float, bool] | None:
    """(time, money received, sold, fee, at the loss limit); None if the snapshots end before the result is known."""
    seen: int = 0
    need = 2 if rules.careful else 1
    for day in range(rules.sell_days):
        start = unlocked + day * DAY
        quote = _quote(item, start)
        if quote is None:
            return None
        fee = rules.fee_at(item.title, quote[0] - TICK, start, start)
        price = max(quote[0] - TICK, (1 - rules.max_loss) * paid / (1 - fee))
        low = price + TICK if rules.careful else price
        high = price * (1 + rules.premium) if rules.careful else np.inf
        hits = _fill(item.offer_t, item.offer_price, start, start + DAY, low, high, need - seen)
        seen += len(hits)
        if seen >= need:
            return hits[-1], price * (1 - fee), True, fee, price > quote[0] - TICK + 1e-9
    end = unlocked + rules.sell_days * DAY
    quote = _quote(item, end)
    if quote is None:
        return None
    fee = rules.fee_at(item.title, quote[1], end, end)
    return end, quote[1] * (1 - fee), False, fee, False


def simulate(
    item: Item, start: float, end: float, rules: Rules, unresolved: list | None = None
) -> tuple[int, list[Deal]]:
    """One item in hand at a time; orders are placed in [start, end). Returns (orders, deals).

    unresolved, if given, collects (title, bought, paid) of purchases whose result is not known by the
    end of the snapshots (censored); they are not in deals.
    """
    orders, deals, now = 0, [], start
    need = 2 if rules.careful else 1
    while now < end:
        ordered, seen, bought, paid = now, 0, None, 0.0
        for _ in range(rules.wait_days):
            if rules.reset_seen_on_repricing:
                seen = 0
            price = target_price(item, now, rules)
            if price is None:
                break
            high = price - TICK if rules.careful else price
            hits = _fill(item.target_t, item.target_price, now, now + DAY, 0.0, high, need - seen)
            seen += len(hits)
            if seen >= need:
                bought, paid = hits[-1], price
                break
            now += DAY
        orders += now > ordered or bought is not None
        if bought is None:
            now = max(now, ordered + DAY)
            continue
        result = _sell(item, paid, bought + rules.lock_days * DAY, rules)
        if result is None:
            if unresolved is not None:
                unresolved.append((item.title, bought, paid))
            break
        closed, received, sold, fee, at_loss_limit = result
        deals.append(Deal(item.title, ordered, bought, closed, paid, received, sold, fee, at_loss_limit))
        now = closed
    return orders, deals


def bootstrap_ci(deals: list[Deal], samples: int = 4000, seed: int = 7) -> tuple[float, float] | None:
    """95% interval of the mean return; titles are resampled, not deals. None below 5 titles."""
    by_title: dict[str, list[float]] = {}
    for deal in deals:
        by_title.setdefault(deal.title, []).append(deal.ret)
    if len(by_title) < 5:
        return None
    sums = np.array([(sum(r), len(r)) for r in by_title.values()])
    picks = sums[np.random.default_rng(seed).integers(0, len(sums), (samples, len(sums)))].sum(axis=1)
    low, high = np.percentile(picks[:, 0] / picks[:, 1], [2.5, 97.5])
    return float(low), float(high)


def per_month(deals: list[Deal], rules: Rules) -> float:
    """Profit of 30 days per dollar tied up, with the lock and the payout hold, without idle money."""
    profit = sum(d.received - d.paid for d in deals)
    tied = sum(d.paid * ((d.closed - d.ordered) / DAY + rules.payout_days) for d in deals)
    return 30 * profit / tied if tied else 0.0


def items(quotes: dict[str, tuple[Array, Array, Array]], trades: dict[str, list[tuple[float, float, str]]]) -> Iterator[Item]:
    """Join snapshots {title: (t, ask, bid)} with trades {title: [(time, price, type)]}."""
    for title, (t, ask, bid) in quotes.items():
        found = sorted(trades.get(title, []))
        sides = [np.array([(s, p) for s, p, kind in found if kind == side], dtype=float).reshape(-1, 2)
                 for side in ("Target", "Offer")]
        yield Item(title, t.astype(float), ask, bid, sides[0][:, 0], sides[0][:, 1], sides[1][:, 0], sides[1][:, 1])
