"""sigma and rho for the power of the signal test, from prices alone, before the first strategy run.

What it reads: best ask and best bid of the snapshots. What it never does: signals, order-book counts,
trades of the strategy. The result is written once, with its sha256, and then given to
backtest/signal_metrics.py as --rho.

Method. The window is cut into windows of 7 days (the trade lock) and of 1 day. The return of a title
in a window is the change of the middle price between its two edges; a missing or inverted quote at an
edge drops that window, nothing is interpolated. From every return the mean of the other titles in the
same window is subtracted, as in M1.

sigma_window      spread of these excess returns, one title in one window
sigma_title_mean  spread between titles of their mean over the windows: the sigma of the power formula
rho               mean correlation inside price groups. Over ALL pairs it is -1/(n-1) by construction
                  once the market mean is subtracted, so it would always say "no correlation". Groups
                  of similar price can still move together, and the bot buys inside a narrow price range.
The larger rho of the two window lengths is used.

rho_raw is the same statistic on the raw returns, without the market subtracted: the common market move
stays inside. It is the rho for the interval of M2 (signal_metrics.py --rho-raw), because M2 is not
market-relative. Both are written by estimate().
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
from typing import Any

import numpy as np

from backtest.maker_run import load_quotes
from backtest.matrix_config import DATASETS

DAY = 86400
HORIZONS: dict[str, int] = {"week": 7 * DAY, "day": DAY}
EDGE_TOLERANCE = 3600
GROUP_EDGES: tuple[float, ...] = (2.0, 5.0, 10.0)  # USD, price at the first known edge
Z = 1.96 + 0.8416  # two-sided 5%, power 80%

Prices = dict[str, dict[int, float]]
Returns = dict[str, dict[int, float]]


def window_returns(prices: Prices, start_ts: int, length: int) -> Returns:
    out: Returns = {}
    for title, points in prices.items():
        out[title] = {}
        for ts, price in points.items():
            k, rest = divmod(ts - start_ts, length)
            later = points.get(ts + length)
            if k >= 0 and rest == 0 and later is not None:
                out[title][k] = later / price - 1.0
    return out


def raw_matrix(returns: Returns) -> np.ndarray:
    """Titles x windows of returns as they are; NaN where there is no return."""
    windows = 1 + max((k for r in returns.values() for k in r), default=-1)
    x = np.full((len(returns), windows), np.nan)
    for i, r in enumerate(returns.values()):
        for k, v in r.items():
            x[i, k] = v
    return x


def excess(returns: Returns) -> np.ndarray:
    """Titles x windows, minus the mean of the OTHER titles in the window; NaN where there is no return."""
    x = raw_matrix(returns)
    n = np.sum(~np.isnan(x), axis=0)
    total = np.nansum(x, axis=0)
    with np.errstate(divide="ignore", invalid="ignore"):
        others = (total - x) / (n - 1)
    others[:, n < 2] = np.nan
    return x - others


def _group(price: float) -> int:
    return sum(price >= edge for edge in GROUP_EDGES)


def _mean_correlation(x: np.ndarray) -> tuple[float, int]:
    """Mean pairwise covariance / mean variance of the rows (true mean 0 in time); and the pairs used."""
    seen = ~np.isnan(x)
    filled = np.where(seen, x, 0.0)
    # sum over pairs i != j of x_i * x_j in a window = (sum)^2 - sum of squares
    n = seen.sum(axis=0)
    pairs = int(np.sum(n * (n - 1)))
    if pairs == 0:
        return 0.0, 0
    cross = float(np.sum(filled.sum(axis=0) ** 2 - (filled**2).sum(axis=0)))
    variance = float((filled**2).sum() / seen.sum())
    return (cross / pairs / variance if variance > 0 else 0.0), pairs


def _horizon(prices: Prices, start_ts: int, length: int, *, market: bool = True) -> dict[str, Any]:
    """market=True: excess returns (for M1). market=False: raw returns, the common market move included (for M2)."""
    returns = {t: r for t, r in window_returns(prices, start_ts, length).items() if r}
    if len(returns) < 2:
        return {"titles": len(returns), "windows": 0, "sigma_window": None, "sigma_title_mean": None, "rho": None}
    x = excess(returns) if market else raw_matrix(returns)
    by_group: dict[int, list[int]] = {}
    for i, t in enumerate(returns):
        by_group.setdefault(_group(prices[t][min(prices[t])]), []).append(i)
    parts = [_mean_correlation(x[rows]) for rows in by_group.values()]
    pairs = sum(p for _, p in parts)
    rho = sum(r * p for r, p in parts) / pairs if pairs else 0.0
    return {
        "titles": len(returns),
        "windows": int(x.shape[1]),
        "sigma_window": round(float(np.nanstd(x)), 6),
        "sigma_title_mean": round(float(np.std(np.nanmean(x, axis=1), ddof=1)), 6),
        "rho": round(max(0.0, rho), 6),
        "rho_by_price_group": {str(g): round(_mean_correlation(x[rows])[0], 6) for g, rows in sorted(by_group.items())},
    }


def detectable_effect(sigma: float, n: int, rho: float) -> float:
    """Smallest true mean seen in 80% of cases with n titles."""
    return Z * sigma * math.sqrt((1.0 + (n - 1) * rho) / n)


def estimate(prices: Prices, start_ts: int) -> dict[str, Any]:
    out: dict[str, Any] = {name: _horizon(prices, start_ts, length) for name, length in HORIZONS.items()}
    rhos = [h["rho"] for h in out.values() if h["rho"] is not None and h["windows"]]
    out["rho"] = max(rhos) if rhos else None
    raw = {name: _horizon(prices, start_ts, length, market=False) for name, length in HORIZONS.items()}
    raw_rhos = [h["rho"] for h in raw.values() if h["rho"] is not None and h["windows"]]
    out["rho_raw"] = max(raw_rhos) if raw_rhos else None  # for M2: the common market move stays in
    sigma = out["week"]["sigma_title_mean"]
    out["detectable_effect_80pct"] = (
        {str(n): round(detectable_effect(sigma, n, out["rho"]), 6) for n in (30, 100, 200, 300)}
        if sigma is not None and out["rho"] is not None
        else None
    )
    return out


def load_mid_prices(snapshot_dir: Path, min_run_id: int, start_ts: int, end_ts: int) -> Prices:
    """Middle prices on the daily grid; load_quotes has already dropped inverted and bad rows.

    The price of a grid point is the first valid quote in the hour after it: a collector run may be
    changing over exactly at that minute. No quote in the hour: no price.
    """
    quotes, _ = load_quotes(snapshot_dir, min_run_id)
    out: Prices = {}
    for title, (ts, ask, bid) in quotes.items():
        points: dict[int, float] = {}
        for edge in range(start_ts, end_ts + 1, DAY):
            i = int(np.searchsorted(ts, edge))
            if i < len(ts) and ts[i] <= min(edge + EDGE_TOLERANCE, end_ts):
                points[edge] = float(ask[i] + bid[i]) / 2.0
        if points:
            out[title] = points
    return dict(sorted(out.items()))


def main(argv: list[str] | None = None) -> int:
    v2 = DATASETS["data-v2"]
    parser = argparse.ArgumentParser(description="sigma and rho from prices, before the first strategy run")
    parser.add_argument("--snapshots-dir", type=Path, required=True)
    parser.add_argument("--min-run-id", type=int, default=v2.min_run_id)
    parser.add_argument("--window-start-ts", type=int, default=v2.window_start_ts)
    parser.add_argument("--window-end-ts", type=int, required=True)
    parser.add_argument("--output-json", type=Path, required=True)
    parser.add_argument("--synthetic", action="store_true", help="Generated prices: no criteria needed, marked in the result")
    parser.add_argument("--criteria", type=Path, default=None, help="The approved criteria document")
    parser.add_argument("--criteria-sha256", default=None, help="Its sha256 as approved")
    args = parser.parse_args(argv)
    if not args.synthetic:
        if args.criteria is None or args.criteria_sha256 is None:
            parser.error("collected data needs --criteria and --criteria-sha256 of the approved document")
        if hashlib.sha256(args.criteria.read_bytes()).hexdigest() != args.criteria_sha256:
            parser.error("the criteria document differs from the approved one")
    prices = load_mid_prices(args.snapshots_dir, args.min_run_id, args.window_start_ts, args.window_end_ts)
    result = {
        "synthetic": args.synthetic,
        "criteria_sha256": args.criteria_sha256,
        "window": [args.window_start_ts, args.window_end_ts],
        "titles": len(prices),
        **estimate(prices, args.window_start_ts),
    }
    with open(args.output_json, "x", encoding="utf-8") as f:
        f.write(json.dumps(result, sort_keys=True, indent=2))
    print(json.dumps(result, sort_keys=True))
    print("sha256", hashlib.sha256(args.output_json.read_bytes()).hexdigest())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
