"""Variant C: runs backtest/maker_scheme.py on collected quotes and trades. Analysis only, nothing trades.

Quotes: best ask / bid of collected snapshots (snap_*.csv.gz). Ticks with ask < bid are dropped
(inverted quotes, not usable as a market); ask == bid is valid, as in the bot and in variant A. Trades: deduplicated last-sales from collected_data.py.
Trade times are market history, not decisions, so trades are not cut by visibility here; every
decision (target price, order) uses only the quote at that moment (maker_scheme._quote).

signal_run and the command line write the result in the form of run_one.py --no-capital-limit, so
backtest/signal_metrics.py judges this scheme by the same formulas and in the same correction for
many checks as the variants of the bot. Its rules are fixed in the criteria document.

The market of a trade is read by signal_metrics.market_return_at, the same rule as variant A.
reset_seen (command line --fill careful-reset) is descriptive only: the counter of suitable trades
restarts at each re-pricing. It is named apart and never enters the verdict or the 36 checks.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import json
from pathlib import Path
from typing import Any

import numpy as np

from backtest.collected_data import CollectedSalesIndex, FeesTimeline, load_collected_dir
from backtest.maker_scheme import DAY, Array, Deal, FeeOf, Rules, bootstrap_ci, items, simulate
from backtest.matrix_config import DATASETS
from backtest.signal_metrics import VISIBILITIES, market_return_at
from backtest.snapshots import extract_run_id
from src.utils.fee_schedule import FeeSchedule, parse_customized_fees
from src.utils.fee_utils import UNKNOWN_FEE_RATE
from src.utils.units import usd_to_cents

THRESHOLD = 0.06  # MIN_SPREAD_PCT of the bot: no new number is chosen for this scheme

Quotes = dict[str, tuple[Array, Array, Array]]


def load_quotes(snapshot_dir: Path, min_run_id: int) -> tuple[dict[str, tuple[np.ndarray, np.ndarray, np.ndarray]], dict[str, int]]:
    """{title: (t, ask, bid)} sorted by time, one row per tick, from snap_*.csv(.gz) files of runs >= min_run_id."""
    stats = {"rows": 0, "inverted_dropped": 0, "bad_dropped": 0}
    per: dict[str, dict[int, tuple[float, float]]] = {}
    for path in sorted(snapshot_dir.rglob("snap_*.csv*")):
        run_id = extract_run_id(path.name)
        if run_id is None or run_id < min_run_id:
            continue
        opener = gzip.open if path.suffix == ".gz" else open
        with opener(path, "rt", encoding="utf-8", newline="") as f:
            for row in csv.DictReader(f):
                stats["rows"] += 1
                try:
                    tick, name = int(row["tick_ts"]), row["name"]
                    ask, bid = float(row["best_ask"]), float(row["best_bid"])
                except (KeyError, ValueError):
                    stats["bad_dropped"] += 1
                    continue
                if not (ask > 0 and bid > 0):
                    stats["bad_dropped"] += 1
                    continue
                if ask < bid:
                    stats["inverted_dropped"] += 1
                    continue
                per.setdefault(name, {})[tick] = (ask, bid)
    quotes = {}
    for name, ticks in per.items():
        ts = sorted(ticks)
        quotes[name] = (
            np.array(ts, dtype=float),
            np.array([ticks[t][0] for t in ts], dtype=float),
            np.array([ticks[t][1] for t in ts], dtype=float),
        )
    return quotes, stats


def run_maker(
    snapshot_dir: Path,
    index: CollectedSalesIndex,
    min_run_id: int,
    *,
    careful: bool,
    fee: float,
    threshold: float = 0.0,
    premium: float = 0.05,
) -> dict[str, Any]:
    quotes, qstats = load_quotes(snapshot_dir, min_run_id)
    trades = {name: index.trades_for(name) for name in quotes}
    rules = Rules(threshold=threshold, careful=careful, fee=fee, premium=premium)
    all_t = [q[0] for q in quotes.values() if len(q[0])]
    if not all_t:
        return {"titles": 0, "deals": 0, "quotes": qstats}
    start, end = float(min(a[0] for a in all_t)), float(max(a[-1] for a in all_t))
    deals, orders, unresolved = [], 0, []
    for item in items(quotes, trades):
        n_orders, d = simulate(item, start, end, rules, unresolved)
        orders += n_orders
        deals.extend(d)
    returns = [d.ret for d in deals]
    return {
        "variant": "C-careful" if careful else "C-optimistic",
        "fee": fee,
        "threshold": threshold,
        "titles": len(quotes),
        "orders": orders,
        "deals": len(deals),
        "unsold_deals": sum(1 for d in deals if not d.sold),
        "unresolved_purchases": len(unresolved),
        "mean_return": float(np.mean(returns)) if returns else None,
        "ci95_titles": bootstrap_ci(deals),
        "window_days": (end - start) / 86400,
        "quotes": qstats,
    }


def fee_by_title(fees: FeesTimeline) -> FeeOf:
    """The fee as in src/utils/fee_utils.py: the list known at the decision, 10% when there is none."""
    parsed: dict[int, FeeSchedule] = {}

    def fee(title: str, price: float, known_at: float, sold_at: float) -> float:
        raw = fees.at(int(known_at))
        if raw is None:
            return UNKNOWN_FEE_RATE
        schedule = parsed.get(id(raw))
        if schedule is None:
            schedule = parsed[id(raw)] = parse_customized_fees(raw)
        rate = schedule.fee_fraction(title, usd_to_cents(price), int(sold_at))
        return rate if 0 < rate < 1 else UNKNOWN_FEE_RATE

    return fee


def market_return(quotes: Quotes, title: str, start: float, end: float) -> float | None:
    """The market of variant C is the market of variant A: signal_metrics.market_return_at, one rule."""
    return market_return_at(quotes, title, start, end)


def last_order_ts(window_end_ts: float, rules: Rules) -> float:
    """No orders after it: a later one may stay open at the end of the data, and the deals that did
    close by then would be the quick, better ones."""
    return window_end_ts - (rules.wait_days + rules.lock_days + rules.sell_days) * DAY


def _share(count: int, of: int) -> dict[str, int | float | None]:
    return {"count": count, "of": of, "share": round(count / of, 6) if of else None}


def scheme_shares(*, orders: int, deals: list[Deal], unresolved: int) -> dict[str, dict[str, int | float | None]]:
    """How the orders and the deals ended. Descriptive: no verdict uses it. Share is None if `of` is 0."""
    sold = [d for d in deals if d.sold]
    return {
        "unfilled_orders": _share(orders - len(deals) - unresolved, orders),
        "unsold_deals": _share(len(deals) - len(sold), len(deals)),
        "sales_at_loss_limit": _share(sum(d.at_loss_limit for d in sold), len(sold)),
    }


def signal_run(
    quotes: Quotes, index: CollectedSalesIndex, fees: FeesTimeline, start_ts: float, end_ts: float, *,
    careful: bool, reset_seen: bool = False,
) -> dict[str, Any]:
    """The scheme without a limit of money, in the form that signal_metrics.py reads.

    reset_seen: descriptive run only (careful, counter reset at each re-pricing); its name says so.
    """
    rules = Rules(threshold=THRESHOLD, careful=careful, fee=fee_by_title(fees), reset_seen_on_repricing=reset_seen)
    trades = {name: index.trades_for(name) for name in quotes}
    orders, unresolved = 0, []
    deals: list[Deal] = []
    for item in items(quotes, trades):
        n, found = simulate(item, start_ts, last_order_ts(end_ts, rules), rules, unresolved)
        orders += n
        deals.extend(found)
    return {
        "no_capital_limit": True,
        "variant": ("C-careful-reset" if reset_seen else "C-careful") if careful else "C-optimistic",
        "threshold": THRESHOLD,
        "window": [start_ts, end_ts],
        "orders": orders,
        "unsold_deals": sum(1 for d in deals if not d.sold),
        "shares": scheme_shares(orders=orders, deals=deals, unresolved=len(unresolved)),
        "closed_trades": [
            {
                "title": d.title,
                "buy_price": d.paid,
                "sell_price": d.received / (1 - d.fee),
                "fee_rate": d.fee,
                "acquired_at": d.bought,
                "exit_ts": d.closed,
                "sold": d.sold,
                "market_return": market_return(quotes, d.title, d.bought, d.closed),
            }
            for d in deals
        ],
        "open_positions": [{"title": t, "acquired_at": at, "buy_price": paid} for t, at, paid in unresolved],
    }


def main(argv: list[str] | None = None) -> int:
    v2 = DATASETS["data-v2"]
    parser = argparse.ArgumentParser(description="Variant C (own targets) on collected data, for signal_metrics.py")
    parser.add_argument("--collected-dir", type=Path, required=True)
    parser.add_argument("--window-end-ts", type=int, required=True)
    parser.add_argument("--visibility", choices=VISIBILITIES, required=True)
    parser.add_argument("--fill", choices=("careful", "optimistic", "careful-reset"), default="careful",
                        help="careful-reset: descriptive only, the counter restarts at each re-pricing")
    parser.add_argument("--output-json", type=Path, required=True)
    parser.add_argument("--synthetic", action="store_true", help="Generated data: no criteria needed, marked in the result")
    parser.add_argument("--criteria", type=Path, default=None, help="The approved criteria document")
    parser.add_argument("--criteria-sha256", default=None, help="Its sha256 as approved")
    args = parser.parse_args(argv)
    if not args.synthetic:
        if args.criteria is None or args.criteria_sha256 is None:
            parser.error("collected data needs --criteria and --criteria-sha256 of the approved document")
        if hashlib.sha256(args.criteria.read_bytes()).hexdigest() != args.criteria_sha256:
            parser.error("the criteria document differs from the approved one")
    index, fees, stats = load_collected_dir(args.collected_dir, v2.min_run_id, visibility=args.visibility)
    quotes, quote_stats = load_quotes(args.collected_dir, v2.min_run_id)
    end = args.window_end_ts
    quotes = {n: (t[t <= end], a[t <= end], b[t <= end]) for n, (t, a, b) in quotes.items()}
    result = {
        **signal_run(quotes, index, fees, v2.window_start_ts, end, careful=args.fill != "optimistic",
                     reset_seen=args.fill == "careful-reset"),
        "synthetic": args.synthetic,
        "criteria_sha256": args.criteria_sha256,
        "visibility": args.visibility,
        "collected": stats,
        "quotes": quote_stats,
    }
    with open(args.output_json, "x", encoding="utf-8") as f:
        f.write(json.dumps(result, sort_keys=True, indent=2))
    # No returns here: the only place that shows them is signal_metrics.py, all variants together.
    print(json.dumps({"orders": result["orders"], "deals": len(result["closed_trades"]),
                      "open": len(result["open_positions"])}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
