"""Signal test (a): is there an edge against the market (M1) and does it earn money (M2).

One trade, bought at P and sold at S with the sell fee f:
  net return     r = (S * (1 - f) - P) / P       the fee is subtracted here and only here
  market return  m = mean over the OTHER titles of their price change between the two ticks
  excess return  e = r - m
M1 = mean of e and M2 = mean of r, first inside a title, then over the titles: a title is one
observation however often it was traded. The market price of a title is the middle of its best ask
and best bid. A quote is valid if ask >= bid > 0 (the bot's rule: ask == bid is valid, ask < bid is
inverted). The market price of a title at a trade edge is its last valid quote at or before the edge,
if that quote is at most MARKET_QUOTE_AGE_S (one hour) old; a title without one is left out, nothing is
interpolated. Variants A and C use this one rule (market_changes, market_return_at). Only prices enter m:
no fee, no signal, no trades of the strategy.

Intervals: bootstrap over titles, percentiles 2.5 and 97.5. Titles that move together carry less
information, so the deviations are stretched by sqrt(1 + (n - 1) * rho). M1 is market-relative and uses
rho of the excess returns; M2 is not, and uses rho_raw of the raw returns (the common market move stays
in). Both come from backtest/price_dispersion.py, fixed before the first run. Without either there is
no verdict.

Descriptive lines (descriptive): the market beside M2, Holm over the main cells, and variant C with the
counter reset at each re-pricing. They never enter the verdict, the cells or the 36 checks.

Reads the JSON of run_one.py --no-capital-limit; nothing here trades or talks to the network.
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

import numpy as np

from backtest.metrics import BOOTSTRAP_B, BOOTSTRAP_SEED
from backtest.past_attempts import past_attempts
from backtest.snapshots import is_valid_quote

METRICS: tuple[str, ...] = ("M1", "M2")
# None = the collected fee of the title at the time of the sale (main result), else a flat rate.
FEES: dict[str, float | None] = {"by_title": None, "flat_5pct": 0.05, "flat_2pct": 0.02}
MAIN_FEE = "by_title"
VISIBILITIES: tuple[str, ...] = ("end", "start")
MAIN_VISIBILITY = "end"

FDR_Q = 0.10
MAX_CENSORED_SHARE = 0.30
MIN_TITLES = 30
MIN_MARKET_TITLES = 30
MARKET_QUOTE_AGE_S = 3600  # an older quote is not the market price of that moment
BOT_SCAN_TITLES = 100  # Config.MAX_SCAN_TITLES: the live bot looks only at the cheapest 100

YES, NO, UNKNOWN = "yes", "no", "not enough data"


# --- one trade -------------------------------------------------------------------------------


def net_return(trade: dict[str, Any], flat_fee: float | None = None) -> float:
    fee = float(trade["fee_rate"]) if flat_fee is None else flat_fee
    buy = float(trade["buy_price"])
    return (float(trade["sell_price"]) * (1.0 - fee) - buy) / buy


def excess_return(trade: dict[str, Any], flat_fee: float | None = None) -> float:
    return net_return(trade, flat_fee) - float(trade["market_return"])


QuoteSeries = tuple[np.ndarray, np.ndarray, np.ndarray]  # (tick times, best ask, best bid), sorted by time


def quote_series(
    timeline: Iterable[tuple[int, dict[str, Any]]], edges: Iterable[float] | None = None
) -> dict[str, QuoteSeries]:
    """{title: (t, ask, bid)} of the valid quotes in a timeline of {title: quote} per tick.

    With edges, only the ticks within MARKET_QUOTE_AGE_S before an edge are kept: the market reads
    no other tick, so the memory does not grow with the whole collection.
    """
    E = np.sort(np.asarray(list(edges), dtype=np.float64)) if edges is not None else None
    rows: dict[str, list[tuple[float, float, float]]] = {}
    for tick_ts, quotes in timeline:
        if E is not None:
            k = int(np.searchsorted(E, tick_ts, side="left"))
            if k >= len(E) or E[k] - tick_ts > MARKET_QUOTE_AGE_S:
                continue
        for title, q in quotes.items():
            if is_valid_quote(q.best_ask, q.best_bid):
                rows.setdefault(title, []).append((float(tick_ts), float(q.best_ask), float(q.best_bid)))
    out: dict[str, QuoteSeries] = {}
    for title, items in rows.items():
        items.sort()
        arr = np.asarray(items, dtype=np.float64)
        out[title] = (arr[:, 0], arr[:, 1], arr[:, 2])
    return out


def market_changes(quotes: dict[str, QuoteSeries], title: str, start: float, end: float) -> list[float]:
    """Change of the middle price of every OTHER title between start and end.

    The one rule for variant A and variant C: at each edge the last valid quote at or before it is
    used, and only if it is at most MARKET_QUOTE_AGE_S old. A title without such a quote at both
    edges is left out; nothing is interpolated.
    """
    changes: list[float] = []
    for other, (t, ask, bid) in quotes.items():
        if other == title or len(t) == 0:
            continue
        i, j = (int(np.searchsorted(t, when, side="right")) - 1 for when in (start, end))
        if i >= 0 and j >= 0 and start - t[i] <= MARKET_QUOTE_AGE_S and end - t[j] <= MARKET_QUOTE_AGE_S:
            changes.append(float((ask[j] + bid[j]) / (ask[i] + bid[i]) - 1.0))
    return changes


def market_return_at(
    quotes: dict[str, QuoteSeries], title: str, start: float, end: float, min_titles: int = MIN_MARKET_TITLES
) -> float | None:
    """Mean market change between start and end; None if fewer than min_titles titles have both quotes."""
    changes = market_changes(quotes, title, start, end)
    return float(np.mean(changes)) if len(changes) >= max(1, min_titles) else None


def attach_market_returns(
    closed_trades: list[dict[str, Any]],
    timeline: Iterable[tuple[int, dict[str, Any]]],
    min_titles: int = MIN_MARKET_TITLES,
) -> None:
    """Add market_return (None if fewer than min_titles titles have both quotes) and market_titles.

    One sweep over the timeline. At each trade edge only one number per title is kept, the middle price
    of its last valid quote if that quote is at most MARKET_QUOTE_AGE_S old (NaN otherwise). The memory
    is therefore trades x titles numbers, not the whole collection. Same rule as market_return_at.
    """
    edges = sorted({float(t[k]) for t in closed_trades for k in ("acquired_at", "exit_ts")})
    snaps: dict[float, np.ndarray] = {}
    index: dict[str, int] = {}
    last_mid: list[float] = []
    last_t: list[float] = []
    k = 0

    def snapshot(edge: float) -> None:
        mid = np.asarray(last_mid, dtype=np.float64)
        age_ok = edge - np.asarray(last_t, dtype=np.float64) <= MARKET_QUOTE_AGE_S
        snaps[edge] = np.where(age_ok, mid, np.nan)

    for tick_ts, quotes in timeline:
        while k < len(edges) and edges[k] < tick_ts:
            snapshot(edges[k])
            k += 1
        for title, q in quotes.items():
            if not is_valid_quote(q.best_ask, q.best_bid):
                continue
            i = index.get(title)
            if i is None:
                i = index[title] = len(last_mid)
                last_mid.append(0.0)
                last_t.append(-np.inf)
            last_mid[i] = (float(q.best_ask) + float(q.best_bid)) / 2.0
            last_t[i] = float(tick_ts)
    while k < len(edges):
        snapshot(edges[k])
        k += 1

    for trade in closed_trades:
        start = snaps[float(trade["acquired_at"])]
        end = snaps[float(trade["exit_ts"])]
        n = min(len(start), len(end))
        ok = np.isfinite(start[:n]) & np.isfinite(end[:n])
        own = index.get(trade["title"])
        if own is not None and own < n:
            ok[own] = False
        changes = end[:n][ok] / start[:n][ok] - 1.0
        trade["market_titles"] = int(changes.size)
        trade["market_return"] = float(np.mean(changes)) if changes.size >= max(1, min_titles) else None


# --- one cell: metric x fee x visibility -----------------------------------------------------


def _title_means(trades: list[dict[str, Any]], metric: str, flat_fee: float | None) -> dict[str, float]:
    by_title: dict[str, list[float]] = {}
    for t in trades:
        if metric == "M1":
            if t.get("market_return") is None:
                continue
            value = excess_return(t, flat_fee)
        else:
            value = net_return(t, flat_fee)
        by_title.setdefault(str(t["title"]), []).append(value)
    return {title: float(np.mean(v)) for title, v in sorted(by_title.items())}


def _interval(
    mean: float, boot: np.ndarray, stretch: float
) -> dict[str, float]:
    """95% interval and one-sided p-value (true mean <= 0) from stretched bootstrap means."""
    wide = mean + (boot - mean) * stretch
    low, high = np.percentile(wide, [2.5, 97.5], method="linear")
    return {
        "mean": round(mean, 6),
        "ci_low": round(float(low), 6),
        "ci_high": round(float(high), 6),
        "p_value": round((1 + int(np.sum(wide <= 0.0))) / (len(wide) + 1), 6),
    }


def evaluate_metric(
    trades: list[dict[str, Any]],
    metric: str,
    flat_fee: float | None,
    *,
    rho: float = 0.0,
    n_boot: int = BOOTSTRAP_B,
    seed: int = BOOTSTRAP_SEED,
) -> dict[str, Any]:
    means = _title_means(trades, metric, flat_fee)
    n = len(means)
    cell: dict[str, Any] = {
        "titles": n,
        "trades": len(trades),
        "trades_without_market": sum(1 for t in trades if t.get("market_return") is None),
    }
    if n == 0:
        return {**cell, "n_eff": 0.0, "mean": None, "ci_low": None, "ci_high": None, "p_value": 1.0}
    values = np.asarray(list(means.values()), dtype=np.float64)
    design_effect = 1.0 + (n - 1) * max(0.0, rho)
    rng = np.random.default_rng(seed)
    boot = np.concatenate([  # in blocks: 10 000 x 300 indices at once are not needed
        values[rng.integers(0, n, size=(min(1000, n_boot - done), n))].mean(axis=1)
        for done in range(0, n_boot, 1000)
    ])
    return {
        **cell,
        "n_eff": round(n / design_effect, 6),
        **_interval(float(values.mean()), boot, float(np.sqrt(design_effect))),
    }


def bootstrap_difference(
    better: list[dict[str, Any]],
    base: list[dict[str, Any]],
    metric: str = "M1",
    *,
    rho: float = 0.0,
    n_boot: int = BOOTSTRAP_B,
    seed: int = BOOTSTRAP_SEED,
) -> dict[str, Any]:
    """Mean over titles of `better` minus `base`, main fee. Titles are resampled jointly for both."""
    a, b = _title_means(better, metric, None), _title_means(base, metric, None)
    titles = sorted(set(a) | set(b))
    if not a or not b:
        return {"titles": len(titles), "mean": None, "ci_low": None, "ci_high": None, "p_value": 1.0}
    va = np.array([a.get(t, np.nan) for t in titles])
    vb = np.array([b.get(t, np.nan) for t in titles])
    rng = np.random.default_rng(seed)
    boot = []
    for _ in range(n_boot):
        idx = rng.integers(0, len(titles), size=len(titles))
        xa, xb = va[idx], vb[idx]
        xa, xb = xa[~np.isnan(xa)], xb[~np.isnan(xb)]
        if len(xa) and len(xb):
            boot.append(xa.mean() - xb.mean())
    stretch = float(np.sqrt(1.0 + (len(titles) - 1) * max(0.0, rho)))
    return {
        "titles": len(titles),
        **_interval(float(np.nanmean(va) - np.nanmean(vb)), np.asarray(boot), stretch),
    }


# --- all cells together ----------------------------------------------------------------------


def benjamini_hochberg(p_values: Sequence[float], q: float = FDR_Q) -> list[bool]:
    """Which hypotheses are rejected while the expected share of false ones stays at most q."""
    m = len(p_values)
    order = sorted(range(m), key=lambda i: p_values[i])
    last = 0
    for k, i in enumerate(order, start=1):
        if p_values[i] <= q * k / m:
            last = k
    rejected = [False] * m
    for i in order[:last]:
        rejected[i] = True
    return rejected


def _cell_key(variant: str, visibility: str, fee: str, metric: str) -> str:
    return f"{variant}|{visibility}|{fee}|{metric}"


def _same_sign(cells: dict[str, dict[str, Any]], variant: str, metric: str) -> bool:
    means = [cells[_cell_key(variant, v, f, metric)]["mean"] for v in VISIBILITIES for f in FEES]
    return None not in means and (all(x > 0 for x in means) or all(x < 0 for x in means))


def _verdict(
    cells: dict[str, dict[str, Any]],
    variant: str,
    censored: dict[str, float],
    rho: float | None,
    rho_raw: float | None,
) -> dict[str, Any]:
    m1 = cells[_cell_key(variant, MAIN_VISIBILITY, MAIN_FEE, "M1")]
    m2 = cells[_cell_key(variant, MAIN_VISIBILITY, MAIN_FEE, "M2")]
    why: list[str] = []
    if rho is None:
        why.append("rho is not given: the width of the intervals is unknown")
    if rho_raw is None:
        why.append("rho of the raw returns (for M2, market included) is not given")
    if m1["titles"] < MIN_TITLES:
        why.append(f"titles with a market-relative result: {m1['titles']} < {MIN_TITLES}")
    if max(censored.values()) > MAX_CENSORED_SHARE:
        why.append(f"censored positions: {max(censored.values()):.1%} > {MAX_CENSORED_SHARE:.0%}")
    if not why and not _same_sign(cells, variant, "M1"):
        why.append("M1 changes its sign with the fee or the visibility rule")
    if why:
        return {"edge": UNKNOWN, "may_trade": NO, "why": why}
    if m1["ci_low"] > 0 and m1["significant"]:
        edge = YES
    elif m1["ci_high"] < 0:
        edge = NO
    else:
        return {"edge": UNKNOWN, "may_trade": NO, "why": ["the interval of M1 contains zero"]}
    if edge == NO:
        return {"edge": NO, "may_trade": NO, "why": ["M1 is below zero"]}
    if m2["ci_low"] > 0 and m2["significant"] and _same_sign(cells, variant, "M2"):
        return {"edge": YES, "may_trade": YES, "why": []}
    return {"edge": YES, "may_trade": NO, "why": ["M2 is not reliably above zero"]}


def _reachable(run: dict[str, Any]) -> list[dict[str, Any]]:
    """Closed trades the live bot could have seen: among its 100 cheapest titles at the buy."""
    rank = {b["row_id"]: b.get("scan_rank") for b in run.get("buy_trades", [])}
    return [t for t in run["closed_trades"] if (rank.get(t.get("row_id")) or BOT_SCAN_TITLES + 1) <= BOT_SCAN_TITLES]


def _holm(p_values: Sequence[float]) -> list[float]:
    """Holm step-down adjusted p-values (monotone), in the order of the input."""
    m = len(p_values)
    order = sorted(range(m), key=lambda i: p_values[i])
    adjusted = [0.0] * m
    running = 0.0
    for rank, i in enumerate(order):
        running = max(running, min(1.0, (m - rank) * p_values[i]))
        adjusted[i] = running
    return adjusted


def _descriptive(
    runs: dict[str, dict[str, dict[str, Any]]],
    cells: dict[str, dict[str, Any]],
    reset_runs: dict[str, dict[str, Any]] | None,
    boot_m1: dict[str, Any],
    boot_m2: dict[str, Any],
) -> dict[str, Any]:
    """Lines printed beside the verdict. They use no verdict and are not in the 36 checks.

    market_beside_M2: the mean market return of the trades next to the main M2 of each variant.
    holm_main_cells: Holm adjustment over the main cells (main fee and visibility, M1 and M2 per variant).
    careful_reset: variant C with the counter reset at each re-pricing, for each visibility.
    """
    market: dict[str, Any] = {}
    main_keys = []
    for variant, by_visibility in runs.items():
        trades = [t for t in by_visibility[MAIN_VISIBILITY]["closed_trades"] if t.get("market_return") is not None]
        market[variant] = {
            "trades_with_market": len(trades),
            "mean_market_return": round(float(np.mean([t["market_return"] for t in trades])), 6) if trades else None,
            "M2_main_mean": cells[_cell_key(variant, MAIN_VISIBILITY, MAIN_FEE, "M2")]["mean"],
        }
        main_keys += [_cell_key(variant, MAIN_VISIBILITY, MAIN_FEE, m) for m in METRICS]
    adjusted = _holm([cells[k]["p_value"] for k in main_keys])
    holm = {k: {"p_value": cells[k]["p_value"], "p_holm": round(a, 6)} for k, a in zip(main_keys, adjusted, strict=True)}
    careful_reset = None
    if reset_runs is not None:
        careful_reset = {}
        for visibility in VISIBILITIES:
            run = reset_runs[visibility]
            closed = run["closed_trades"]
            careful_reset[visibility] = {
                "M1": evaluate_metric(closed, "M1", None, **boot_m1),
                "M2": evaluate_metric(closed, "M2", None, **boot_m2),
                "shares": run.get("shares"),
            }
    return {"market_beside_M2": market, "holm_main_cells": holm, "careful_reset": careful_reset}


def build_signal_report(
    runs: dict[str, dict[str, dict[str, Any]]],
    *,
    rho: float | None,
    rho_raw: float | None = None,
    reset_runs: dict[str, dict[str, Any]] | None = None,
    n_boot: int = BOOTSTRAP_B,
    seed: int = BOOTSTRAP_SEED,
) -> dict[str, Any]:
    """runs[variant][visibility] = result JSON of run_one.py --no-capital-limit.

    reset_runs[visibility]: variant C with the counter reset at each re-pricing. Descriptive only: it is
    never in cells, verdicts or the correction.

    M1 is market-relative, so its interval uses rho (excess returns). M2 is not, so its interval uses
    rho_raw (raw returns: the common market move is inside the correlation).
    """
    cells: dict[str, dict[str, Any]] = {}
    censored: dict[str, dict[str, float]] = {}
    reachable: dict[str, Any] = {}
    boot_m1 = {"rho": rho or 0.0, "n_boot": n_boot, "seed": seed}
    boot_m2 = {"rho": rho_raw or 0.0, "n_boot": n_boot, "seed": seed}
    for variant, by_visibility in runs.items():
        for visibility in VISIBILITIES:
            run = by_visibility[visibility]
            if run.get("no_capital_limit") is not True:
                raise ValueError(f"{variant}/{visibility}: not a no_capital_limit run")
            closed, open_n = run["closed_trades"], len(run["open_positions"])
            total = len(closed) + open_n
            censored.setdefault(variant, {})[visibility] = round(open_n / total, 6) if total else 0.0
            for fee_name, fee in FEES.items():
                for metric in METRICS:
                    boot = boot_m1 if metric == "M1" else boot_m2
                    cells[_cell_key(variant, visibility, fee_name, metric)] = evaluate_metric(
                        closed, metric, fee, **boot
                    )
        main_run = by_visibility[MAIN_VISIBILITY]
        if "buy_trades" in main_run:
            reachable[variant] = {
            m: evaluate_metric(_reachable(main_run), m, None, **(boot_m1 if m == "M1" else boot_m2)) for m in METRICS
        }
        else:  # variant C has no scan rank at the buy: the line would be empty by construction
            reachable[variant] = {"not_computed": "this variant writes no buy_trades, so no scan_rank"}
    keys = sorted(cells)
    for key, rejected in zip(keys, benjamini_hochberg([cells[k]["p_value"] for k in keys]), strict=True):
        cells[key]["significant"] = rejected
    names = list(runs)
    descriptive = _descriptive(runs, cells, reset_runs, boot_m1, boot_m2)
    return {
        "cells": cells,
        "censored_share": censored,
        "verdicts": {v: _verdict(cells, v, censored[v], rho, rho_raw) for v in names},
        "difference_M1": {
            f"{v} - {names[0]}": bootstrap_difference(
                runs[v][MAIN_VISIBILITY]["closed_trades"],
                runs[names[0]][MAIN_VISIBILITY]["closed_trades"],
                **boot_m1,
            )
            for v in names[1:]
        },
        "reachable_by_the_bot_descriptive": reachable,
        "maker_shares_descriptive": {
            v: {vis: run["shares"] for vis, run in by_visibility.items()}
            for v, by_visibility in runs.items()
            if all("shares" in run for run in by_visibility.values())
        },
        "past_attempts": past_attempts(),
        "descriptive": descriptive,
        "parameters": {
            "rho": rho, "rho_raw": rho_raw, "n_boot": n_boot, "seed": seed, "fdr_q": FDR_Q, "min_titles": MIN_TITLES,
            "min_market_titles": MIN_MARKET_TITLES, "max_censored_share": MAX_CENSORED_SHARE,
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="M1 and M2 of the signal test from run_one.py results")
    parser.add_argument("--run", action="append", required=True, metavar="VARIANT:VISIBILITY=RUN.json",
                        help="e.g. A:end=a_end.json; each variant needs both 'end' and 'start'. The first is the base")
    parser.add_argument("--rho", type=float, default=None, help="from price_dispersion.py; without it: no verdict")
    parser.add_argument("--rho-raw", type=float, default=None,
                        help="rho of the raw returns, from price_dispersion.py; the interval of M2; without it: no verdict")
    parser.add_argument("--reset-run", action="append", default=[], metavar="VISIBILITY=RUN.json",
                        help="variant C with the counter reset at each re-pricing (descriptive only)")
    parser.add_argument("--output-json", type=Path, required=True)
    args = parser.parse_args(argv)
    runs: dict[str, dict[str, dict[str, Any]]] = {}
    for item in args.run:
        name, _, path = item.partition("=")
        variant, _, visibility = name.rpartition(":")
        if not variant or visibility not in VISIBILITIES or not path:
            parser.error(f"bad --run {item!r}")
        runs.setdefault(variant, {})[visibility] = json.loads(Path(path).read_text(encoding="utf-8"))
    for variant, by_visibility in runs.items():
        if set(by_visibility) != set(VISIBILITIES):
            parser.error(f"variant {variant!r} needs both visibilities {VISIBILITIES}")
    reset_runs: dict[str, dict[str, Any]] | None = None
    if args.reset_run:
        reset_runs = {}
        for item in args.reset_run:
            visibility, _, path = item.partition("=")
            if visibility not in VISIBILITIES or not path:
                parser.error(f"bad --reset-run {item!r}")
            reset_runs[visibility] = json.loads(Path(path).read_text(encoding="utf-8"))
        if set(reset_runs) != set(VISIBILITIES):
            parser.error("--reset-run needs both visibilities")
    report = build_signal_report(runs, rho=args.rho, rho_raw=args.rho_raw, reset_runs=reset_runs)
    with open(args.output_json, "x", encoding="utf-8") as f:
        f.write(json.dumps(report, sort_keys=True, indent=2))
    print(json.dumps(report["verdicts"], sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
