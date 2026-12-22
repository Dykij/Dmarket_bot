"""Variant C: runs backtest/maker_scheme.py on collected quotes and trades. Analysis only, nothing trades.

Quotes: best ask / bid of collected snapshots (snap_*.csv.gz). Ticks with ask <= bid are dropped
(inverted quotes, not usable as a market). Trades: deduplicated last-sales from collected_data.py.
Trade times are market history, not decisions, so trades are not cut by visibility here; every
decision (target price, order) uses only the quote at that moment (maker_scheme._quote).
"""

from __future__ import annotations

import csv
import gzip
from pathlib import Path
from typing import Any

import numpy as np

from backtest.collected_data import CollectedSalesIndex
from backtest.maker_scheme import Rules, bootstrap_ci, items, simulate
from backtest.snapshots import extract_run_id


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
                if ask <= bid:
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
