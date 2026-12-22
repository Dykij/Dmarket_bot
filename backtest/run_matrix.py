"""Owner entry point for the 4x2 backtest v2 matrix with strict pre-flight gates.

Modes (O6, 2026-12-08):
- full matrix (default): 8 isolated runs in sequence, then report.json/report.md;
- ``--cell NAME``: one cell (e.g. ``M1_43``) -> runs/NAME.json + runs/NAME.manifest.json
  (sha256 of the JSON, data/code identity, Python/platform, elapsed) — for GitHub Actions;
- ``--aggregate-from DIR``: report from 8 cell outputs after verifying sha256 and identity;
  the report is byte-identical to the full-matrix report for the same inputs.

``--required-tag`` (P4b, 2026-12-08, only with ``--cell``): ``bt-v4`` (default) or
``bt-v4-probe`` for the GitHub probe run (real ``M0_43``/``M1_43`` before the official
run). The manifest records the tag; aggregation accepts only ``bt-v4``, so probe cells
cannot enter the official report. O3b (2026-12-11): bt-v4 cells run with ``--no-buy-inverted``
(no purchasable offer on inverted ticks); manifest key ``buy_inverted``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import sqlite3
import subprocess
import sys
import tempfile
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

from backtest.matrix_config import (  # noqa: F401
    BALANCES,
    CELLS,
    DATASETS,
    EXPECTED_DATASET_SHA256,
    FROZEN_REAL_DATA_COMMIT,
    MODES,
    REQUIRED_TAG,
    DatasetProfile,
)
from backtest.matrix_gates import (  # noqa: F401
    GateError,
    _git_output,
    _run_preflight_gates,
    check_clean_working_tree,
    check_head_matches_tag,
)
from backtest.matrix_report import (  # noqa: F401
    _build_matrix_report,
    _render_matrix_markdown,
    _write_report,
)
from backtest.run_one import build_isolated_env
from backtest.snapshots import extract_run_id

# Stage-2 before/after (2026-12-13, owner: «просто все на github перенести»): single cells only, never aggregated.
STAGE2_TAGS: tuple[str, ...] = ("bt-s2-before", "bt-s2-after")
# Signal test on data-v2: variant A (the code as it is) and A+B (with the patches kept for after the backtest).
SIGNAL_TAGS: tuple[str, ...] = ("bt-sig-a", "bt-sig-ab")
CELL_TAGS: tuple[str, ...] = (REQUIRED_TAG, "bt-v4-probe", *STAGE2_TAGS, *SIGNAL_TAGS)
# O3b (2026-12-11, owner: «3, делай оба варианта»)
BUY_INVERTED: bool = False
# Cells outside the official 8-cell matrix: allowed only with --cell, never part of aggregation.
# Balance None: no capital limit (signal test, engine.NO_CAPITAL_CONFIG).
EXTRA_CELLS: dict[str, tuple[str, float | None]] = {
    "M1-ALL_1000": ("M1-ALL", 1000.0),
    "M1_SIGNAL": ("M1", None),
}
MANIFEST_IDENTITY_KEYS: tuple[str, ...] = (
    "data_commit",
    "tree_hash",
    "files_count",
    "sha256_manifest",
    "sha256_concat",
    "code_head",
    "code_tag",
    "buy_inverted",
    "dataset",
    "window_end_ts",
    "visibility",
    "criteria_sha256",
    "synthetic_test",
    "python_version",
)


def _check_dataset(
    dataset: str,
    window_end_ts: int | None,
    visibility: str,
    criteria_sha256: str | None,
    synthetic_test: bool,
) -> DatasetProfile:
    """Gates of the dataset, before anything is read. Returns the profile with its window closed."""
    if dataset not in DATASETS:
        raise GateError(f"Gate (dataset) failed: unknown dataset {dataset!r}; expected one of {sorted(DATASETS)}")
    profile = DATASETS[dataset]
    if profile.window_end_ts is not None:
        if window_end_ts is not None:
            raise GateError(f"Gate (dataset) failed: the window of {dataset!r} is fixed, drop --window-end-ts")
    elif window_end_ts is None or window_end_ts <= profile.warmup_end_ts:
        raise GateError(
            f"Gate (dataset) failed: {dataset!r} needs --window-end-ts after its warm-up ({profile.warmup_end_ts})"
        )
    if visibility != "end" and not profile.collected:
        raise GateError(f"Gate (dataset) failed: --visibility has no meaning for {dataset!r}: no collected files")
    if profile.collected and not synthetic_test and not re.fullmatch(r"[0-9a-f]{64}", criteria_sha256 or ""):
        raise GateError(
            f"Gate (criteria) failed: {dataset!r} needs --criteria-sha256 of the approved criteria document"
        )
    return replace(profile, window_end_ts=profile.window_end_ts or window_end_ts)


def _buy_inverted(profile: DatasetProfile) -> bool:
    return BUY_INVERTED if profile.buy_inverted is None else profile.buy_inverted


def _extract_and_hash_snapshots(
    repo_root: Path,
    data_commit: str,
    sorted_paths: list[str],
    dest_dir: Path,
    profile: DatasetProfile,
) -> tuple[str, str]:
    """Extract snap_*/ticks_* of the dataset (and sales_*/fees_*/run_* if it has them); hash every file."""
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
            keep = run_id is not None and run_id >= profile.min_run_id
        else:  # load_collected_dir drops pilots and failed runs itself, by run_*.json
            keep = profile.collected and fname.startswith(("sales_", "fees_", "run_"))
        if keep:
            out_file = dest_dir / rel_path
            out_file.parent.mkdir(parents=True, exist_ok=True)
            out_file.write_bytes(raw_bytes)

    sha_manifest = hashlib.sha256("\n".join(manifest_lines).encode("utf-8")).hexdigest()
    sha_concat = concat_hasher.hexdigest()
    return sha_manifest, sha_concat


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
    dataset: str = "data",
    window_end_ts: int | None = None,
    visibility: str = "end",
    criteria_sha256: str | None = None,
) -> dict[str, Any]:
    """Execute pre-flight gates, extract snapshots, run 8 isolated processes, write report."""
    profile = _check_dataset(dataset, window_end_ts, visibility, criteria_sha256, synthetic_test)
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

    raw_runs: dict[str, dict[str, Any]] = {}
    with tempfile.TemporaryDirectory(prefix="bt4_matrix_snaps_") as snap_tmp:
        snaps_dir = Path(snap_tmp)
        sha_manifest, sha_concat = _extract_and_hash_snapshots(
            repo_root=repo_root,
            data_commit=data_commit,
            sorted_paths=sorted_paths,
            dest_dir=snaps_dir,
            profile=profile,
        )
        for run_key, (mode, balance) in CELLS.items():
            raw_runs[run_key] = _run_cell(
                run_key=run_key,
                mode=mode,
                balance=balance,
                snaps_dir=snaps_dir,
                runs_dir=runs_dir,
                titles_json=titles_json,
                profile=profile,
                visibility=visibility,
            )

    report = _build_matrix_report(
        raw_runs=raw_runs,
        synthetic_test=synthetic_test,
        data_commit=data_commit,
        tree_hash=expect_tree_hash,
        files_count=expect_files,
        sha_manifest=sha_manifest,
        sha_concat=sha_concat,
        head_sha=head_sha,
        tag_name=tag_name,
        python_version=platform.python_version(),
    )
    _write_report(out_dir, report, synthetic_test)
    return report


def _run_cell(
    *,
    run_key: str,
    mode: str,
    balance: float | None,
    snaps_dir: Path,
    runs_dir: Path,
    titles_json: Path | None,
    profile: DatasetProfile,
    visibility: str,
) -> dict[str, Any]:
    """Run one (mode, balance) cell in an isolated run_one.py process; return its result JSON."""
    run_one_script = Path(__file__).resolve().parent / "run_one.py"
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
            *(["--no-capital-limit"] if balance is None else ["--start-balance", str(balance)]),
            "--min-run-id",
            str(profile.min_run_id),
            "--window-start-ts",
            str(profile.window_start_ts),
            "--window-end-ts",
            str(profile.window_end_ts),
            "--warmup-end-ts",
            str(profile.warmup_end_ts),
        ]
        if not _buy_inverted(profile):
            cmd.append("--no-buy-inverted")
        if profile.collected:
            cmd.extend(["--collected-dir", str(snaps_dir), "--visibility", visibility])
        if titles_json is not None:
            cmd.extend(["--titles-json", str(titles_json)])
        subprocess.check_call(cmd, env=clean_env)
    return json.loads(run_json.read_text(encoding="utf-8"))


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def execute_cell(
    *,
    cell: str,
    repo_root: Path,
    data_commit: str,
    expect_tree_hash: str,
    expect_files: int,
    out_dir: Path,
    i_understand: bool,
    synthetic_test: bool = False,
    titles_json: Path | None = None,
    required_tag: str = REQUIRED_TAG,
    dataset: str = "data",
    window_end_ts: int | None = None,
    visibility: str = "end",
    criteria_sha256: str | None = None,
) -> dict[str, Any]:
    """Run ONE matrix cell with the same gates; write runs/<cell>.json and runs/<cell>.manifest.json."""
    profile = _check_dataset(dataset, window_end_ts, visibility, criteria_sha256, synthetic_test)
    if required_tag not in CELL_TAGS:
        raise GateError(f"Gate (tag) failed: --required-tag must be one of {list(CELL_TAGS)}")
    single_cells = {**CELLS, **EXTRA_CELLS}
    if cell not in single_cells:
        raise GateError(f"Gate (cell) failed: unknown cell {cell!r}; expected one of {sorted(single_cells)}")
    mode, balance = single_cells[cell]
    head_sha, tag_name, sorted_paths = _run_preflight_gates(
        repo_root=repo_root,
        data_commit=data_commit,
        expect_tree_hash=expect_tree_hash,
        expect_files=expect_files,
        out_dir=out_dir,
        i_understand=i_understand,
        synthetic_test=synthetic_test,
        required_tag=required_tag,
    )
    out_dir.mkdir(parents=True, exist_ok=False)
    runs_dir = out_dir / "runs"
    runs_dir.mkdir(parents=True, exist_ok=False)

    t0 = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="bt4_cell_snaps_") as snap_tmp:
        snaps_dir = Path(snap_tmp)
        sha_manifest, sha_concat = _extract_and_hash_snapshots(
            repo_root=repo_root,
            data_commit=data_commit,
            sorted_paths=sorted_paths,
            dest_dir=snaps_dir,
            profile=profile,
        )
        run_result = _run_cell(
            run_key=cell,
            mode=mode,
            balance=balance,
            snaps_dir=snaps_dir,
            runs_dir=runs_dir,
            titles_json=titles_json,
            profile=profile,
            visibility=visibility,
        )
    elapsed = time.monotonic() - t0
    run_buy_inverted = run_result.get("buy_inverted")
    if run_buy_inverted is not _buy_inverted(profile):
        raise GateError(
            f"Gate (buy_inverted) failed: run JSON has {run_buy_inverted!r}, expected {_buy_inverted(profile)!r}"
        )

    manifest: dict[str, Any] = {
        "cell": cell,
        "mode": mode,
        "start_balance": balance,
        "json_file": f"{cell}.json",
        "json_sha256": _sha256_file(runs_dir / f"{cell}.json"),
        "data_commit": data_commit,
        "tree_hash": expect_tree_hash,
        "files_count": expect_files,
        "sha256_manifest": sha_manifest,
        "sha256_concat": sha_concat,
        "code_head": head_sha,
        "code_tag": tag_name,
        "buy_inverted": run_buy_inverted,
        "dataset": dataset,
        "window_end_ts": profile.window_end_ts,
        "visibility": visibility,
        "criteria_sha256": criteria_sha256,
        "synthetic_test": synthetic_test,
        "python_version": platform.python_version(),
        "python_build": " ".join(platform.python_build()),
        "python_compiler": platform.python_compiler(),
        "platform": platform.platform(),
        "sqlite_version": sqlite3.sqlite_version,
        "elapsed_s": round(elapsed, 1),
    }
    with open(runs_dir / f"{cell}.manifest.json", "x", encoding="utf-8") as f_m:
        f_m.write(json.dumps(manifest, sort_keys=True, indent=2))
    return manifest


def aggregate_cells(
    *,
    from_dir: Path,
    repo_root: Path,
    data_commit: str,
    expect_tree_hash: str,
    expect_files: int,
    out_dir: Path,
    i_understand: bool,
    synthetic_test: bool = False,
    dataset: str = "data",
    window_end_ts: int | None = None,
    visibility: str = "end",
    criteria_sha256: str | None = None,
) -> dict[str, Any]:
    """Build the matrix report from 8 cell outputs (any layout under from_dir) after verification.

    Checks: the same gates as a full run; exactly one manifest per cell (all 8); sha256 of every
    cell JSON equals its manifest; identity fields (data, code, tag, Python version, synthetic
    flag) are equal across cells and match the arguments and the local HEAD.
    """
    profile = _check_dataset(dataset, window_end_ts, visibility, criteria_sha256, synthetic_test)
    head_sha, tag_name, _ = _run_preflight_gates(
        repo_root=repo_root,
        data_commit=data_commit,
        expect_tree_hash=expect_tree_hash,
        expect_files=expect_files,
        out_dir=out_dir,
        i_understand=i_understand,
        synthetic_test=synthetic_test,
    )
    manifests: dict[str, dict[str, Any]] = {}
    json_paths: dict[str, Path] = {}
    for mpath in sorted(from_dir.rglob("*.manifest.json")):
        man = json.loads(mpath.read_text(encoding="utf-8"))
        cell = man.get("cell")
        if cell not in CELLS:
            raise GateError(f"Gate (aggregate) failed: unknown cell in {mpath.name}")
        if cell in manifests:
            raise GateError(f"Gate (aggregate) failed: duplicate manifest for cell {cell}")
        jpath = mpath.parent / f"{cell}.json"
        if not jpath.is_file():
            raise GateError(f"Gate (aggregate) failed: missing {cell}.json next to its manifest")
        if _sha256_file(jpath) != man.get("json_sha256"):
            raise GateError(f"Gate (aggregate) failed: sha256 mismatch for {cell}.json")
        manifests[cell] = man
        json_paths[cell] = jpath
    missing = sorted(set(CELLS) - set(manifests))
    if missing:
        raise GateError(f"Gate (aggregate) failed: missing cells {missing}")

    expected = {
        "data_commit": data_commit,
        "tree_hash": expect_tree_hash,
        "files_count": expect_files,
        "code_head": head_sha,
        "code_tag": tag_name,
        "buy_inverted": _buy_inverted(profile),
        "dataset": dataset,
        "window_end_ts": profile.window_end_ts,
        "visibility": visibility,
        "criteria_sha256": criteria_sha256,
        "synthetic_test": synthetic_test,
    }
    first = manifests[next(iter(CELLS))]
    for cell, man in manifests.items():
        for key in MANIFEST_IDENTITY_KEYS:
            if man.get(key) != first.get(key):
                raise GateError(f"Gate (aggregate) failed: {key} differs between cells ({cell})")
        for key, val in expected.items():
            if man.get(key) != val:
                raise GateError(f"Gate (aggregate) failed: {key} of {cell} != expected")

    raw_runs = {
        cell: json.loads(json_paths[cell].read_text(encoding="utf-8")) for cell in CELLS
    }
    for cell in CELLS:
        if raw_runs[cell].get("buy_inverted") != manifests[cell].get("buy_inverted"):
            raise GateError(f"Gate (aggregate) failed: buy_inverted of {cell} run JSON != manifest")
    report = _build_matrix_report(
        raw_runs=raw_runs,
        synthetic_test=synthetic_test,
        data_commit=data_commit,
        tree_hash=expect_tree_hash,
        files_count=expect_files,
        sha_manifest=first["sha256_manifest"],
        sha_concat=first["sha256_concat"],
        head_sha=head_sha,
        tag_name=tag_name,
        python_version=first["python_version"],
    )
    out_dir.mkdir(parents=True, exist_ok=False)
    _write_report(out_dir, report, synthetic_test)
    with open(out_dir / "cells_manifest.json", "x", encoding="utf-8") as f_c:
        f_c.write(json.dumps([manifests[c] for c in CELLS], sort_keys=True, indent=2))
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run backtest v2 4x2 matrix")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--cell", choices=sorted({**CELLS, **EXTRA_CELLS}), default=None)
    group.add_argument("--aggregate-from", type=Path, default=None)
    parser.add_argument("--required-tag", choices=CELL_TAGS, default=REQUIRED_TAG)
    parser.add_argument("--data-commit", required=True)
    parser.add_argument("--expect-tree-hash", required=True)
    parser.add_argument("--expect-files", type=int, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--i-understand-single-run", action="store_true")
    parser.add_argument("--synthetic-test", action="store_true")
    parser.add_argument("--repo-root", type=Path, default=None)
    parser.add_argument("--titles-json", type=Path, default=None)
    parser.add_argument("--dataset", choices=sorted(DATASETS), default="data")
    parser.add_argument("--window-end-ts", type=int, default=None, help="End of collection, unix time (data-v2)")
    parser.add_argument("--visibility", choices=["end", "start"], default="end")
    parser.add_argument("--criteria-sha256", default=None, help="sha256 of the approved criteria (data-v2)")
    args = parser.parse_args(argv)

    repo_root = args.repo_root or Path(__file__).resolve().parent.parent
    common = {
        "repo_root": repo_root,
        "data_commit": args.data_commit,
        "expect_tree_hash": args.expect_tree_hash,
        "expect_files": args.expect_files,
        "out_dir": args.out_dir,
        "i_understand": args.i_understand_single_run,
        "synthetic_test": args.synthetic_test,
        "dataset": args.dataset,
        "window_end_ts": args.window_end_ts,
        "visibility": args.visibility,
        "criteria_sha256": args.criteria_sha256,
    }
    try:
        if args.required_tag != REQUIRED_TAG and args.cell is None:
            raise GateError(f"Gate (tag) failed: --required-tag other than {REQUIRED_TAG} is only allowed with --cell")
        if args.cell is not None:
            execute_cell(
                cell=args.cell, titles_json=args.titles_json, required_tag=args.required_tag, **common
            )
        elif args.aggregate_from is not None:
            aggregate_cells(from_dir=args.aggregate_from, **common)
        else:
            execute_matrix(titles_json=args.titles_json, **common)
    except GateError as exc:
        sys.stderr.write(f"{exc}\n")
        return 2
    return 0


if __name__ == "__main__":
    os.environ.setdefault("TZ", "Europe/Bucharest")
    raise SystemExit(main())
