"""Owner entry point for running the 4x2 backtest v2 matrix with strict pre-flight gates."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from backtest.metrics import build_report, compute_mode_deltas, render_markdown
from backtest.run_one import build_isolated_env
from backtest.snapshots import DEFAULT_MIN_RUN_ID, extract_run_id, identify_git_dataset

MODES: tuple[str, ...] = ("M0", "M1", "M1-E3", "M1-S0")
BALANCES: tuple[float, ...] = (43.0, 1000.0)
FROZEN_REAL_DATA_COMMIT = "ed8c5f6d512bb9e59d7dba2b1857efcb286ed994"
EXPECTED_DATASET_SHA256 = "2207734d8e778af76761dd84c91e310cd4e11a2bda066db162d54fc7d536fccd"
REQUIRED_TAG = "bt-v1"


class GateError(RuntimeError):
    """Raised when a pre-flight gate fails."""


def check_clean_working_tree(status_output: str) -> None:
    """Gate (c): fail if git status --porcelain is non-empty."""
    if status_output.strip():
        raise GateError("Gate (c) failed: working tree is not clean (git status --porcelain is non-empty)")


def check_head_matches_tag(head_sha: str, tag_sha: str | None, tag_name: str = REQUIRED_TAG) -> None:
    """Gate (d): fail if tag is missing or HEAD != tag commit."""
    if not tag_sha:
        raise GateError(f"Gate (d) failed: tag {tag_name!r} not found")
    if head_sha.strip() != tag_sha.strip():
        raise GateError(f"Gate (d) failed: HEAD ({head_sha.strip()}) != {tag_name} ({tag_sha.strip()})")


def _git_output(repo_root: Path, args: list[str]) -> str:
    return subprocess.check_output(
        ["/usr/bin/git", *args],
        cwd=str(repo_root),
        text=True,
    ).strip()


def _run_preflight_gates(
    *,
    repo_root: Path,
    data_commit: str,
    expect_tree_hash: str,
    expect_files: int,
    out_dir: Path,
    i_understand: bool,
    synthetic_test: bool,
) -> tuple[str, str, list[str]]:
    """Run gates (p.3) and (a)-(f) BEFORE reading any snapshot contents."""
    if synthetic_test and data_commit == FROZEN_REAL_DATA_COMMIT:
        raise GateError("Gate (synthetic): --synthetic-test cannot be used with frozen real data commit")

    if not i_understand:
        raise GateError("Gate (a) failed: --i-understand-single-run is required")

    if out_dir.exists():
        raise GateError(f"Gate (b) failed: --out-dir already exists ({out_dir.name})")

    head_sha = _git_output(repo_root, ["rev-parse", "HEAD"])
    tag_name = "SYNTHETIC" if synthetic_test else REQUIRED_TAG

    if not synthetic_test:
        status_out = subprocess.check_output(
            ["/usr/bin/git", "status", "--porcelain"],
            cwd=str(repo_root),
            text=True,
        )
        check_clean_working_tree(status_out)

        tag_proc = subprocess.run(
            ["/usr/bin/git", "rev-parse", f"{REQUIRED_TAG}^{{commit}}"],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
        )
        tag_sha = tag_proc.stdout.strip() if tag_proc.returncode == 0 else None
        check_head_matches_tag(head_sha, tag_sha, REQUIRED_TAG)

    identity = identify_git_dataset(commit=data_commit, subdir="snapshots", repo_root=repo_root)
    if identity.tree_hash != expect_tree_hash:
        raise GateError(
            f"Gate (e) failed: tree hash {identity.tree_hash} != expected {expect_tree_hash}"
        )

    if len(identity.paths) != expect_files:
        raise GateError(
            f"Gate (f) failed: snapshots file count {len(identity.paths)} != expected {expect_files}"
        )

    return head_sha, tag_name, identity.paths


def _extract_and_hash_snapshots(
    repo_root: Path,
    data_commit: str,
    sorted_paths: list[str],
    dest_dir: Path,
) -> tuple[str, str]:
    """Extract snap_*/ticks_* (run_id >= 37779348705) and compute both dataset sha256 candidates."""
    manifest_lines: list[str] = []
    concat_hasher = hashlib.sha256()

    for rel_path in sorted_paths:
        raw_bytes = subprocess.check_output(
            ["/usr/bin/git", "show", f"{data_commit}:{rel_path}"],
            cwd=str(repo_root),
        )
        file_sha = hashlib.sha256(raw_bytes).hexdigest()
        manifest_lines.append(f"{rel_path}\0{file_sha}")
        concat_hasher.update(raw_bytes)

        fname = Path(rel_path).name
        if fname.startswith("snap_") or fname.startswith("ticks_"):
            run_id = extract_run_id(fname)
            if run_id is not None and run_id >= DEFAULT_MIN_RUN_ID:
                out_file = dest_dir / rel_path
                out_file.parent.mkdir(parents=True, exist_ok=True)
                out_file.write_bytes(raw_bytes)

    sha_manifest = hashlib.sha256("\n".join(manifest_lines).encode("utf-8")).hexdigest()
    sha_concat = concat_hasher.hexdigest()
    return sha_manifest, sha_concat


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


def execute_matrix(
    *,
    repo_root: Path,
    data_commit: str,
    expect_tree_hash: str,
    expect_files: int,
    out_dir: Path,
    i_understand: bool,
    synthetic_test: bool = False,
    titles_json: Path | None = None,
) -> dict[str, Any]:
    """Execute pre-flight gates, extract snapshots, run 8 isolated processes, write report."""
    head_sha, tag_name, sorted_paths = _run_preflight_gates(
        repo_root=repo_root,
        data_commit=data_commit,
        expect_tree_hash=expect_tree_hash,
        expect_files=expect_files,
        out_dir=out_dir,
        i_understand=i_understand,
        synthetic_test=synthetic_test,
    )

    out_dir.mkdir(parents=True, exist_ok=False)
    runs_dir = out_dir / "runs"
    runs_dir.mkdir(parents=True, exist_ok=False)

    run_one_script = Path(__file__).resolve().parent / "run_one.py"
    raw_runs: dict[str, dict[str, Any]] = {}
    runs_by_balance: dict[str, dict[str, dict[str, Any]]] = {}

    with tempfile.TemporaryDirectory(prefix="bt4_matrix_snaps_") as snap_tmp:
        snaps_dir = Path(snap_tmp)
        sha_manifest, sha_concat = _extract_and_hash_snapshots(
            repo_root=repo_root,
            data_commit=data_commit,
            sorted_paths=sorted_paths,
            dest_dir=snaps_dir,
        )

        for mode in MODES:
            for balance in BALANCES:
                bal_int = int(balance)
                run_key = f"{mode}_{bal_int}"
                run_json = runs_dir / f"{run_key}.json"
                if run_json.exists():
                    raise FileExistsError(f"Run output already exists: {run_json.name}")

                with tempfile.TemporaryDirectory(prefix=f"bt4_m_{run_key}_") as work_tmp:
                    work_dir = Path(work_tmp)
                    data_dir = work_dir / "data"
                    data_dir.mkdir(parents=True, exist_ok=True)
                    clean_env = build_isolated_env(work_dir=work_dir, data_dir=data_dir, mode=mode)
                    cmd = [
                        sys.executable,
                        "-I",
                        "-B",
                        str(run_one_script),
                        "--snapshots-dir",
                        str(snaps_dir),
                        "--output-json",
                        str(run_json),
                        "--mode",
                        mode,
                        "--start-balance",
                        str(balance),
                        "--min-run-id",
                        str(DEFAULT_MIN_RUN_ID),
                    ]
                    if titles_json is not None:
                        cmd.extend(["--titles-json", str(titles_json)])
                    subprocess.check_call(cmd, env=clean_env)

                res = json.loads(run_json.read_text(encoding="utf-8"))
                raw_runs[run_key] = res
                runs_by_balance.setdefault(str(bal_int), {})[mode] = res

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

    report: dict[str, Any] = {
        "synthetic_test": synthetic_test,
        "data_commit": data_commit,
        "tree_hash": expect_tree_hash,
        "files_count": expect_files,
        "sha256_manifest": sha_manifest,
        "sha256_concat": sha_concat,
        "matches_expected_sha256": (
            sha_manifest == EXPECTED_DATASET_SHA256 or sha_concat == EXPECTED_DATASET_SHA256
        ),
        "code_head": head_sha,
        "code_tag": tag_name,
        "python_version": platform.python_version(),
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
        "runs": reports_by_run,
    }

    with open(out_dir / "report.json", "x", encoding="utf-8") as f_json:
        f_json.write(json.dumps(report, sort_keys=True, indent=2))
    with open(out_dir / "report.md", "x", encoding="utf-8") as f_md:
        f_md.write(_render_matrix_markdown(report, synthetic_test=synthetic_test))

    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run backtest v2 4x2 matrix")
    parser.add_argument("--data-commit", required=True)
    parser.add_argument("--expect-tree-hash", required=True)
    parser.add_argument("--expect-files", type=int, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--i-understand-single-run", action="store_true")
    parser.add_argument("--synthetic-test", action="store_true")
    parser.add_argument("--repo-root", type=Path, default=None)
    parser.add_argument("--titles-json", type=Path, default=None)
    args = parser.parse_args(argv)

    repo_root = args.repo_root or Path(__file__).resolve().parent.parent
    try:
        execute_matrix(
            repo_root=repo_root,
            data_commit=args.data_commit,
            expect_tree_hash=args.expect_tree_hash,
            expect_files=args.expect_files,
            out_dir=args.out_dir,
            i_understand=args.i_understand_single_run,
            synthetic_test=args.synthetic_test,
            titles_json=args.titles_json,
        )
    except GateError as exc:
        sys.stderr.write(f"{exc}\n")
        return 2
    return 0


if __name__ == "__main__":
    os.environ.setdefault("TZ", "Europe/Bucharest")
    raise SystemExit(main())
