"""Scheme "target in, showcase out": fills, locks, prices and the loss limit on a hand-made market."""

import numpy as np
import pytest

from backtest.maker_scheme import DAY, Item, Rules, bootstrap_ci, items, per_month, simulate

HOUR = 3600


def market(trades, ask=10.0, bid=7.0, days=60, change=None) -> Item:
    t = np.arange(0, days * DAY, HOUR)
    asks, bids = np.full(len(t), ask), np.full(len(t), bid)
    if change:
        day, new_ask, new_bid = change
        asks[t >= day * DAY], bids[t >= day * DAY] = new_ask, new_bid
    return next(items({"X": (t, asks, bids)}, {"X": trades}))


def deals(item, careful=False, end=1, **kw):
    return simulate(item, 0, end * DAY, Rules(threshold=0.10, careful=careful, **kw))


def test_optimistic_round_trip_takes_the_first_trades_and_waits_for_the_lock():
    item = market([(HOUR, 7.0, "Target"), (3 * DAY, 10.0, "Offer"), (8 * DAY, 10.0, "Offer")])
    orders, (deal,) = deals(item)
    assert orders == 1
    assert (deal.bought, deal.closed, deal.sold) == (HOUR, 8 * DAY, True)  # the sale of day 3 is in the lock
    assert deal.paid == pytest.approx(7.01)
    assert deal.received == pytest.approx(9.99 * 0.9)


def test_careful_needs_two_trades_and_same_second_copies_are_one():
    copies = [(HOUR, 7.0, "Target")] * 5
    assert deals(market(copies), careful=True) == (1, [])
    item = market([*copies, (2 * HOUR, 7.0, "Target"), (8 * DAY, 10.0, "Offer"), (9 * DAY, 10.0, "Offer")])
    _, (deal,) = deals(item, careful=True)
    assert (deal.bought, deal.closed, deal.sold) == (2 * HOUR, 9 * DAY, True)


def test_careful_ignores_purchases_of_special_items():
    buys = [(HOUR, 7.0, "Target"), (2 * HOUR, 7.0, "Target")]
    item = market([*buys, (8 * DAY, 14.0, "Offer"), (9 * DAY, 14.0, "Offer")])
    assert not deals(item, careful=True)[1][0].sold
    assert deals(item)[1][0].sold


def test_a_target_sale_above_our_price_does_not_fill_us():
    assert deals(market([(HOUR, 7.5, "Target")])) == (1, [])


def test_no_order_below_the_threshold_or_outside_the_price_limits():
    trades = [(HOUR, 1.0, "Target")]
    assert deals(market(trades, ask=10, bid=8.5)) == (0, [])
    assert deals(market(trades, ask=0.4, bid=0.2)) == (0, [])
    assert deals(market(trades, ask=7, bid=7)) == (0, [])


def test_unsold_item_is_valued_at_the_best_target():
    _, (deal,) = deals(market([(HOUR, 7.0, "Target")], change=(5, 5.0, 4.0)))
    assert not deal.sold
    assert deal.received == pytest.approx(4.0 * 0.9)
    assert deal.closed == HOUR + 21 * DAY


def test_listing_never_goes_below_the_loss_limit():
    item = market([(HOUR, 7.0, "Target"), (8 * DAY, 5.0, "Offer"), (9 * DAY, 7.0, "Offer")], change=(5, 5.0, 4.0))
    _, (deal,) = deals(item)
    assert deal.sold and deal.closed == 9 * DAY
    assert deal.ret == pytest.approx(-0.15)


def test_deal_without_a_known_result_is_dropped():
    assert deals(market([(HOUR, 7.0, "Target")], days=15)) == (1, [])


def test_summary_numbers():
    item = market([(HOUR, 7.0, "Target"), (8 * DAY, 10.0, "Offer")])
    _, found = deals(item)
    profit = 9.99 * 0.9 - 7.01
    assert per_month(found, Rules(0.1, False)) == pytest.approx(30 * profit / (7.01 * 15))
    assert bootstrap_ci(found) is None


@pytest.mark.parametrize(("showcase", "at_limit"), [(9.36, False), (9.35, True)])
def test_a_tie_of_the_showcase_and_the_loss_limit_is_not_a_sale_at_the_limit(showcase, at_limit):
    """Paid 9.90, so the limit is 0.85 * 9.90 / 0.9 = 9.35. In floats it comes out above 9.36 - 0.01."""
    trades = [(HOUR, 9.89, "Target"), (8 * DAY, 9.35, "Offer")]
    _, (deal,) = deals(market(trades, ask=14.0, bid=9.89, change=(5, showcase, 8.0)))
    assert deal.sold and deal.received == pytest.approx(9.35 * 0.9)
    assert deal.at_loss_limit is at_limit


def test_an_unsold_item_is_not_a_sale_at_the_limit():
    _, (deal,) = deals(market([(HOUR, 7.0, "Target")], change=(5, 5.0, 4.0)))
    assert (deal.sold, deal.at_loss_limit) == (False, False)
