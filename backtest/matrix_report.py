"""Builds and writes report.json and report.md of a backtest matrix."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from backtest.matrix_config import BALANCES, CELLS, EXPECTED_DATASET_SHA256, MODES
from backtest.matrix_gates import (  # noqa: F401
    GateError,
    _git_output,
    _run_preflight_gates,
    check_clean_working_tree,
    check_head_matches_tag,
)
from backtest.metrics import build_report, compute_mode_deltas, render_markdown
from backtest.past_attempts import past_attempts


def _uncorrected_intervals(reports_by_run: dict[str, dict[str, Any]]) -> dict[str, Any]:
    return {
        "count": sum(len(by_exit) for run in reports_by_run.values() for by_exit in run["bootstrap_ci"].values()),
        "note": "95% intervals of the mean, given without a correction for their number.",
    }


def _past_attempts_lines(past: dict[str, Any]) -> list[str]:
    lines = [
        "## Past Attempts on Real Data",
        f"Confirmed: `{past['confirmed']}` | Not confirmed: `{past['not_confirmed']}`. {past['note']}",
        "",
        "| Name | Date | Data | Tested | Source | Confirmed |",
        "|---|---|---|---|---|---|",
    ]
    lines.extend(
        f"| {a['name']} | {a['date']} | {a['dataset']} | {a['tested']} | {a['source']} | "
        f"{'yes' if a['confirmed'] else 'no'} |"
        for a in past["attempts"]
    )
    return [*lines, ""]


def _render_matrix_markdown(report: dict[str, Any], synthetic_test: bool) -> str:
    """Render deterministic Markdown report without absolute paths or run timestamps."""
    lines: list[str] = []
    if synthetic_test:
        lines.append("SYNTHETIC — НЕ РЕЗУЛЬТАТ")
        lines.append("")

    lines.extend([
        "# Backtest v2 Matrix Report",
        "",
        "## Provenance & Configuration",
        f"- Data commit: `{report['data_commit']}`",
        f"- Snapshots tree hash: `{report['tree_hash']}` (`{report['files_count']}` files)",
        f"- Dataset sha256 (manifest): `{report['sha256_manifest']}`",
        f"- Dataset sha256 (concat): `{report['sha256_concat']}`",
        f"- Matches expected sha256 (`{EXPECTED_DATASET_SHA256}`): `{report['matches_expected_sha256']}`",
        f"- Code HEAD: `{report['code_head']}` | Tag: `{report['code_tag']}`",
        f"- Python: `{report['python_version']}` | TZ: `{report['tz']}`",
        f"- Decisions: `D9={report['decisions']['D9']}`, `D10={report['decisions']['D10']}`",
        f"- Specs: `{', '.join(report['spec_refs'])}` | Defs: `{', '.join(report['report_defs'])}`",
        f"- Calendar sha256 by mode: `{json.dumps(report['calendar_sha256_by_mode'], sort_keys=True)}`",
        "",
        "> Примечания: `drawdown_freeze_skips` — циклов, после которых заморозка активна; "
        "разницы режимов — сумма P&L при f=5%, выход по bid.",
        "",
        f"> Intervals in this report: `{report['uncorrected_intervals']['count']}`. "
        f"{report['uncorrected_intervals']['note']}",
        "",
        *_past_attempts_lines(report["past_attempts"]),
    ])

    for bal_key in sorted(report["mode_deltas_by_balance"].keys(), key=lambda x: float(x)):
        deltas = report["mode_deltas_by_balance"][bal_key]
        lines.append(f"## Mode Deltas (Start Balance ${bal_key})")
        lines.append("| Pair | Delta Sum PnL (5% bid) | Delta Closed | Delta Buys | Delta Velocity Skips |")
        lines.append("|---|---:|---:|---:|---:|")
        for label in sorted(deltas.keys()):
            d = deltas[label]
            lines.append(
                f"| {label} | {d['delta_sum_pnl_f05_bid']:.4f} | {d['delta_closed_trades']} | "
                f"{d['delta_buy_trades']} | {d['delta_velocity_skips']} |"
            )
        lines.append("")

    for run_key in sorted(report["runs"].keys()):
        lines.append(render_markdown(report["runs"][run_key]).strip())
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def _build_matrix_report(
    *,
    raw_runs: dict[str, dict[str, Any]],
    synthetic_test: bool,
    data_commit: str,
    tree_hash: str,
    files_count: int,
    sha_manifest: str,
    sha_concat: str,
    head_sha: str,
    tag_name: str,
    python_version: str,
) -> dict[str, Any]:
    """Build the matrix report dict from the 8 run results (shared by full and aggregate modes)."""
    runs_by_balance: dict[str, dict[str, dict[str, Any]]] = {}
    for run_key, (mode, balance) in CELLS.items():
        runs_by_balance.setdefault(str(int(balance)), {})[mode] = raw_runs[run_key]

    calendar_sha256_by_mode = {
        mode: raw_runs[f"{mode}_{int(BALANCES[0])}"]["calendar_sha256"]
        for mode in MODES
    }
    applied_config_by_run = {
        run_key: raw_runs[run_key]["applied_config"]
        for run_key in sorted(raw_runs.keys())
    }
    mode_deltas_by_balance = {
        bal_key: compute_mode_deltas(runs_by_balance[bal_key])
        for bal_key in sorted(runs_by_balance.keys(), key=lambda x: float(x))
    }
    reports_by_run = {
        run_key: build_report(raw_runs[run_key])
        for run_key in sorted(raw_runs.keys())
    }

    return {
        "synthetic_test": synthetic_test,
        "data_commit": data_commit,
        "tree_hash": tree_hash,
        "files_count": files_count,
        "sha256_manifest": sha_manifest,
        "sha256_concat": sha_concat,
        "matches_expected_sha256": (
            sha_manifest == EXPECTED_DATASET_SHA256 or sha_concat == EXPECTED_DATASET_SHA256
        ),
        "code_head": head_sha,
        "code_tag": tag_name,
        "python_version": python_version,
        "tz": "Europe/Bucharest",
        "decisions": {"D9": "A", "D10": "A"},
        "spec_refs": [
            "research/dmarket-backtest-spec-v2-2026-12-05.md",
            "research/dmarket-backtest-spec-v2-addenda-2026-12-05.md",
        ],
        "report_defs": ["P1", "P2", "P3", "P4"],
        "calendar_sha256_by_mode": calendar_sha256_by_mode,
        "applied_config_by_run": applied_config_by_run,
        "mode_deltas_by_balance": mode_deltas_by_balance,
        "uncorrected_intervals": _uncorrected_intervals(reports_by_run),
        "past_attempts": past_attempts(),
        "runs": reports_by_run,
    }


def _write_report(out_dir: Path, report: dict[str, Any], synthetic_test: bool) -> None:
    with open(out_dir / "report.json", "x", encoding="utf-8") as f_json:
        f_json.write(json.dumps(report, sort_keys=True, indent=2))
    with open(out_dir / "report.md", "x", encoding="utf-8") as f_md:
        f_md.write(_render_matrix_markdown(report, synthetic_test=synthetic_test))
