"""Pure §6 metrics, cluster bootstrap, mode deltas, and deterministic Markdown report."""

from __future__ import annotations

from typing import Any

import numpy as np

FEE_GRID: tuple[float, ...] = (0.02, 0.05, 0.07, 0.10)
EXIT_MODES: tuple[str, ...] = ("bid", "ask")
BOOTSTRAP_SEED = 20261205
BOOTSTRAP_B = 10000
UNRELIABLE_BID_THRESHOLD = 0.20


def _trade_exit_price(trade: dict[str, Any], exit_mode: str, is_closed: bool) -> float | None:
    if is_closed:
        val = trade.get("sell_price") if exit_mode == "bid" else trade.get("ask_at_exit")
    else:
        val = trade.get(exit_mode)
    return float(val) if val is not None else None


def _summarize_pnls(pnls: list[float]) -> dict[str, Any]:
    if not pnls:
        return {
            "count": 0,
            "sum_pnl": 0.0,
            "mean_pnl": 0.0,
            "win_share": 0.0,
            "median_pnl": 0.0,
            "p10_pnl": 0.0,
            "p90_pnl": 0.0,
        }
    arr = np.asarray(pnls, dtype=np.float64)
    wins = sum(1 for p in pnls if p > 0.0)
    return {
        "count": len(pnls),
        "sum_pnl": round(float(np.sum(arr)), 6),
        "mean_pnl": round(float(np.mean(arr)), 6),
        "win_share": round(wins / len(pnls), 6),
        "median_pnl": round(float(np.percentile(arr, 50.0, method="linear")), 6),
        "p10_pnl": round(float(np.percentile(arr, 10.0, method="linear")), 6),
        "p90_pnl": round(float(np.percentile(arr, 90.0, method="linear")), 6),
    }


def compute_pnl_grid(
    trades: list[dict[str, Any]],
    *,
    is_closed: bool = True,
    fees: tuple[float, ...] = FEE_GRID,
    exit_modes: tuple[str, ...] = EXIT_MODES,
) -> dict[str, dict[str, dict[str, Any]]]:
    """Compute P&L stats across fee rates x (bid, ask) using exit*(1-f) - buy."""
    grid: dict[str, dict[str, dict[str, Any]]] = {}
    for f in fees:
        f_key = f"{f:.2f}"
        grid[f_key] = {}
        for mode in exit_modes:
            pnls: list[float] = []
            unvalued = 0
            for tr in trades:
                exit_p = _trade_exit_price(tr, mode, is_closed=is_closed)
                if exit_p is None:
                    unvalued += 1
                    continue
                buy_p = float(tr["buy_price"])
                pnls.append(exit_p * (1.0 - f) - buy_p)
            summary = _summarize_pnls(pnls)
            summary["unvalued_count"] = unvalued
            grid[f_key][mode] = summary
    return grid


def compute_hold_stats(closed_trades: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute hold time stats in seconds (median, p10, p90 with method='linear')."""
    if not closed_trades:
        return {"count": 0, "median_seconds": 0.0, "p10_seconds": 0.0, "p90_seconds": 0.0}
    holds = np.asarray(
        [
            float(tr["hold_seconds"] if "hold_seconds" in tr else float(tr["exit_ts"]) - float(tr["acquired_at"]))
            for tr in closed_trades
        ],
        dtype=np.float64,
    )
    return {
        "count": len(closed_trades),
        "median_seconds": round(float(np.percentile(holds, 50.0, method="linear")), 6),
        "p10_seconds": round(float(np.percentile(holds, 10.0, method="linear")), 6),
        "p90_seconds": round(float(np.percentile(holds, 90.0, method="linear")), 6),
    }


def compute_inversion_metrics(result: dict[str, Any]) -> dict[str, Any]:
    """Compute P2 unreliable-bid titles (ask<bid share >= 0.20) and O3 buy shares."""
    shares: dict[str, float] = result.get("title_inversion_share", {})
    unreliable_titles = sorted(
        title for title, share in shares.items() if float(share) >= UNRELIABLE_BID_THRESHOLD
    )
    unreliable_set = set(unreliable_titles)
    buys: list[dict[str, Any]] = result.get("buy_trades", [])
    if not buys:
        buy_inv_share = 0.0
        buy_unrel_share = 0.0
    else:
        buy_inv_share = round(sum(1 for b in buys if b.get("inverted")) / len(buys), 6)
        buy_unrel_share = round(sum(1 for b in buys if b.get("title") in unreliable_set) / len(buys), 6)
    return {
        "unreliable_bid_titles": unreliable_titles,
        "unreliable_bid_titles_count": len(unreliable_titles),
        "buy_inverted_share": buy_inv_share,
        "buy_unreliable_bid_share": buy_unrel_share,
    }


def cluster_bootstrap_pnl(
    closed_trades: list[dict[str, Any]],
    fee: float,
    exit_mode: str,
    *,
    n_boot: int = BOOTSTRAP_B,
    seed: int = BOOTSTRAP_SEED,
) -> dict[str, Any]:
    """Cluster bootstrap of mean trade P&L resampling titles with replacement."""
    clusters: dict[str, list[float]] = {}
    for tr in closed_trades:
        exit_p = _trade_exit_price(tr, exit_mode, is_closed=True)
        if exit_p is None:
            continue
        pnl = exit_p * (1.0 - fee) - float(tr["buy_price"])
        clusters.setdefault(str(tr["title"]), []).append(pnl)

    if not clusters:
        return {
            "mean": 0.0,
            "ci_low": 0.0,
            "ci_high": 0.0,
            "clusters": 0,
            "n_boot": n_boot,
            "seed": seed,
        }

    sorted_titles = sorted(clusters.keys())
    k = len(sorted_titles)
    sums = np.asarray([sum(clusters[t]) for t in sorted_titles], dtype=np.float64)
    counts = np.asarray([len(clusters[t]) for t in sorted_titles], dtype=np.float64)
    point_mean = float(sums.sum() / counts.sum())

    rng = np.random.default_rng(seed)
    idx = rng.integers(0, k, size=(n_boot, k))
    boot_sums = sums[idx].sum(axis=1)
    boot_counts = counts[idx].sum(axis=1)
    boot_means = boot_sums / boot_counts
    ci_low, ci_high = np.percentile(boot_means, [2.5, 97.5], method="linear")

    return {
        "mean": round(point_mean, 6),
        "ci_low": round(float(ci_low), 6),
        "ci_high": round(float(ci_high), 6),
        "clusters": k,
        "n_boot": n_boot,
        "seed": seed,
    }


def compute_bootstrap_grid(
    closed_trades: list[dict[str, Any]],
    *,
    n_boot: int = BOOTSTRAP_B,
    seed: int = BOOTSTRAP_SEED,
) -> dict[str, dict[str, dict[str, Any]]]:
    """Run cluster_bootstrap_pnl for every (fee, exit_mode) pair."""
    out: dict[str, dict[str, dict[str, Any]]] = {}
    for f in FEE_GRID:
        f_key = f"{f:.2f}"
        out[f_key] = {}
        for mode in EXIT_MODES:
            out[f_key][mode] = cluster_bootstrap_pnl(
                closed_trades, f, mode, n_boot=n_boot, seed=seed
            )
    return out


def compute_mode_deltas(runs_by_mode: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Compute M1-M0, M1-E3-M1, M1-S0-M1 deltas at the same start balance."""
    pairs = (
        ("M1-M0", "M1", "M0"),
        ("M1-E3-M1", "M1-E3", "M1"),
        ("M1-S0-M1", "M1-S0", "M1"),
    )
    deltas: dict[str, dict[str, Any]] = {}
    for label, lhs_name, rhs_name in pairs:
        if lhs_name not in runs_by_mode or rhs_name not in runs_by_mode:
            continue
        lhs = runs_by_mode[lhs_name]
        rhs = runs_by_mode[rhs_name]
        if (
            "start_balance_usd" in lhs
            and "start_balance_usd" in rhs
            and float(lhs["start_balance_usd"]) != float(rhs["start_balance_usd"])
        ):
            raise ValueError(
                f"Mismatched start_balance_usd for {label}: "
                f"{lhs['start_balance_usd']} != {rhs['start_balance_usd']}"
            )
        lhs_grid = compute_pnl_grid(lhs.get("closed_trades", []), is_closed=True, fees=(0.05,), exit_modes=("bid",))
        rhs_grid = compute_pnl_grid(rhs.get("closed_trades", []), is_closed=True, fees=(0.05,), exit_modes=("bid",))
        lhs_sum = lhs_grid["0.05"]["bid"]["sum_pnl"]
        rhs_sum = rhs_grid["0.05"]["bid"]["sum_pnl"]
        deltas[label] = {
            "delta_sum_pnl_f05_bid": round(lhs_sum - rhs_sum, 6),
            "delta_closed_trades": int(lhs.get("closed_trades_count", 0)) - int(rhs.get("closed_trades_count", 0)),
            "delta_buy_trades": len(lhs.get("buy_trades", [])) - len(rhs.get("buy_trades", [])),
            "delta_velocity_skips": int(lhs.get("velocity_skips", 0)) - int(rhs.get("velocity_skips", 0)),
        }
    return deltas


def _top_reasons(counts: dict[str, int], limit: int = 10) -> list[tuple[str, int]]:
    return sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:limit]


def build_report(
    result: dict[str, Any],
    runs_by_mode: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build complete §6 metrics report from a single run result (and optional mode comparison)."""
    closed = result.get("closed_trades", [])
    open_pos = result.get("open_positions", [])
    report: dict[str, Any] = {
        "mode": result.get("mode", ""),
        "start_balance_usd": round(float(result.get("start_balance_usd", 0.0)), 6),
        "buys_count": len(result.get("buy_trades", [])),
        "unique_titles_bought": int(result.get("unique_titles_bought", 0)),
        "turnover_usd": round(float(result.get("turnover_usd", 0.0)), 6),
        "cycles_total": int(result.get("cycles_total", 0)),
        "velocity_skips": int(result.get("velocity_skips", 0)),
        "soft_halt_rejections": int(result.get("soft_halt_rejections", 0)),
        "drawdown_freeze_skips": int(result.get("drawdown_freeze_skips", 0)),
        "max_drawdown": round(float(result.get("max_drawdown", 0.0)), 6),
        "exit_shift_count": int(result.get("exit_shift_count", 0)),
        "top_decision_skip_reasons": _top_reasons(result.get("decision_skip_reasons", {})),
        "top_missed_opportunity_reasons": _top_reasons(result.get("missed_opportunity_reasons", {})),
        "top_risk_event_types": _top_reasons(result.get("risk_event_types", {})),
        "top_risk_block_reasons": _top_reasons(result.get("risk_block_reasons", {})),
        "closed_pnl_grid": compute_pnl_grid(closed, is_closed=True),
        "open_pnl_grid": compute_pnl_grid(open_pos, is_closed=False),
        "hold_stats": compute_hold_stats(closed),
        "inversion_metrics": compute_inversion_metrics(result),
        "bootstrap_ci": compute_bootstrap_grid(closed),
    }
    if runs_by_mode is not None:
        report["mode_deltas"] = compute_mode_deltas(runs_by_mode)
    return report


def render_markdown(report: dict[str, Any]) -> str:
    """Render deterministic Markdown summary from build_report() output."""
    lines: list[str] = [
        f"# Backtest Report ({report.get('mode', '')})",
        "",
        f"- Start balance: `${report['start_balance_usd']:.2f}`",
        f"- Buys: `{report['buys_count']}` (unique titles: `{report['unique_titles_bought']}`)",
        f"- Turnover: `${report['turnover_usd']:.2f}`",
        f"- Cycles: `{report['cycles_total']}` | Velocity skips: `{report['velocity_skips']}` | Soft halt rejections: `{report['soft_halt_rejections']}` | Drawdown freeze skips: `{report['drawdown_freeze_skips']}`",
        f"- Max drawdown: `{report['max_drawdown']:.4f}` | Exit shifts: `{report['exit_shift_count']}`",
        "- Pre-trade block reasons: "
        + (
            "; ".join(f"`{reason}`: `{cnt}`" for reason, cnt in report.get("top_risk_block_reasons", []))
            or "`none`"
        ),
        "",
        "## Closed Trades P&L Grid",
        "| Fee | Exit | Count | Sum PnL | Win Share | Median | P10 | P90 | 95% CI Mean |",
        "|---|---|---:|---:|---:|---:|---:|---:|---|",
    ]
    closed_grid = report.get("closed_pnl_grid", {})
    boot_grid = report.get("bootstrap_ci", {})
    for f_key in sorted(closed_grid.keys()):
        for mode in EXIT_MODES:
            cell = closed_grid[f_key][mode]
            ci = boot_grid.get(f_key, {}).get(mode, {})
            ci_str = f"[{ci.get('ci_low', 0.0):.4f}, {ci.get('ci_high', 0.0):.4f}]"
            lines.append(
                f"| {f_key} | {mode} | {cell['count']} | {cell['sum_pnl']:.4f} | "
                f"{cell['win_share']:.4f} | {cell['median_pnl']:.4f} | "
                f"{cell['p10_pnl']:.4f} | {cell['p90_pnl']:.4f} | {ci_str} |"
            )

    lines.extend([
        "",
        "## Open Positions P&L Grid (Last Valid Tick)",
        "| Fee | Exit | Count | Unvalued | Sum PnL |",
        "|---|---|---:|---:|---:|",
    ])
    open_grid = report.get("open_pnl_grid", {})
    for f_key in sorted(open_grid.keys()):
        for mode in EXIT_MODES:
            cell = open_grid[f_key][mode]
            lines.append(
                f"| {f_key} | {mode} | {cell['count']} | {cell['unvalued_count']} | {cell['sum_pnl']:.4f} |"
            )

    hold = report.get("hold_stats", {})
    inv = report.get("inversion_metrics", {})
    lines.extend([
        "",
        "## Hold & Inversion",
        f"- Hold seconds (median / p10 / p90): `{hold.get('median_seconds', 0.0):.1f}` / `{hold.get('p10_seconds', 0.0):.1f}` / `{hold.get('p90_seconds', 0.0):.1f}`",
        f"- Buy inverted share: `{inv.get('buy_inverted_share', 0.0):.4f}` | Buy unreliable-bid share: `{inv.get('buy_unreliable_bid_share', 0.0):.4f}` | Unreliable titles: `{inv.get('unreliable_bid_titles_count', 0)}`",
    ])

    if "mode_deltas" in report and report["mode_deltas"]:
        lines.extend(["", "## Mode Deltas", "| Pair | Delta Sum PnL (5% bid) | Delta Closed | Delta Buys | Delta Velocity Skips |", "|---|---:|---:|---:|---:|"])
        for label in sorted(report["mode_deltas"].keys()):
            d = report["mode_deltas"][label]
            lines.append(
                f"| {label} | {d['delta_sum_pnl_f05_bid']:.4f} | {d['delta_closed_trades']} | {d['delta_buy_trades']} | {d['delta_velocity_skips']} |"
            )

    return "\n".join(lines) + "\n"
