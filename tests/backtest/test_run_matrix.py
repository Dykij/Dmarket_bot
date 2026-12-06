"""Tests for backtest/run_matrix.py gates, synthetic matrix run, and determinism."""

from __future__ import annotations

import csv
import gzip
import io
import json
import subprocess
import sys
from pathlib import Path

import pytest

from backtest.run_matrix import (
    FROZEN_REAL_DATA_COMMIT,
    GateError,
    check_clean_working_tree,
    check_head_matches_tag,
    execute_matrix,
)
from backtest.snapshots import DEFAULT_MIN_RUN_ID, DEFAULT_WINDOW_START_TS

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
TITLE_A = "AK-47 | Redline (Field-Tested)"
TITLE_B = "AWP | Asiimov (Field-Tested)"


def _git(cwd: Path, *args: str) -> str:
    proc = subprocess.run(
        ["/usr/bin/git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        check=True,
    )
    return proc.stdout.strip()


def _make_synthetic_gz_pair() -> tuple[bytes, bytes]:
    t0 = DEFAULT_WINDOW_START_TS
    warmup_end = t0 + 1800  # 6 warmup ticks (0..5)
    t_buy = warmup_end + 300
    t_exit = t_buy + 168 * 3600

    ticks_buf = io.StringIO()
    tw = csv.writer(ticks_buf)
    tw.writerow(["tick_ts", "status"])

    snap_buf = io.StringIO()
    sw = csv.writer(snap_buf)
    sw.writerow(["tick_ts", "name", "best_ask", "best_bid", "ask_count", "bid_count"])

    for i in range(6):
        ts = t0 + i * 300
        tw.writerow([ts, "ok"])
        sw.writerow([ts, TITLE_A, "6.00", "5.50", 5, 5])
        sw.writerow([ts, TITLE_B, "12.00", "11.00", 5, 5])

    # Trading tick with inverted ask < bid so bot buys
    tw.writerow([t_buy, "ok"])
    sw.writerow([t_buy, TITLE_A, "5.00", "7.00", 5, 5])
    sw.writerow([t_buy, TITLE_B, "12.00", "11.00", 5, 5])

    # Exit tick 168h later (valid ask >= bid)
    tw.writerow([t_exit, "ok"])
    sw.writerow([t_exit, TITLE_A, "7.50", "7.00", 5, 5])
    sw.writerow([t_exit, TITLE_B, "12.50", "11.50", 5, 5])

    return (
        gzip.compress(snap_buf.getvalue().encode("utf-8")),
        gzip.compress(ticks_buf.getvalue().encode("utf-8")),
    )


def _init_synthetic_repo(tmp_path: Path, *, with_tag: bool = True) -> tuple[Path, str, str, int]:
    repo = tmp_path / "syn_repo"
    snap_dir = repo / "snapshots" / "batch1"
    snap_dir.mkdir(parents=True)
    _git(repo, "init")
    _git(repo, "config", "user.name", "Test")
    _git(repo, "config", "user.email", "test@example.com")

    snap_gz, ticks_gz = _make_synthetic_gz_pair()
    (snap_dir / f"snap_run{DEFAULT_MIN_RUN_ID}-a1.csv.gz").write_bytes(snap_gz)
    (snap_dir / f"ticks_run{DEFAULT_MIN_RUN_ID}-a1.csv.gz").write_bytes(ticks_gz)

    _git(repo, "add", "snapshots")
    _git(repo, "commit", "-m", "synthetic snapshots")
    if with_tag:
        _git(repo, "tag", "bt-v1")

    commit = _git(repo, "rev-parse", "HEAD")
    tree_hash = _git(repo, "rev-parse", "HEAD:snapshots")
    return repo, commit, tree_hash, 2


def test_unit_gates_c_and_d() -> None:
    check_clean_working_tree("")
    with pytest.raises(GateError, match="clean"):
        check_clean_working_tree(" M backtest/run_matrix.py\n")

    check_head_matches_tag("abc123", "abc123", "bt-v1")
    with pytest.raises(GateError, match="bt-v1"):
        check_head_matches_tag("abc123", None, "bt-v1")
    with pytest.raises(GateError, match="bt-v1"):
        check_head_matches_tag("abc123", "def456", "bt-v1")


def test_preflight_gates_block_invalid_runs(tmp_path: Path) -> None:
    repo, commit, tree_hash, expect_files = _init_synthetic_repo(tmp_path, with_tag=True)

    # Gate p.3: --synthetic-test with frozen real data commit is forbidden
    out_p3 = tmp_path / "out_p3"
    proc_p3 = subprocess.run(
        [
            sys.executable,
            "-B",
            str(REPO_ROOT / "backtest" / "run_matrix.py"),
            "--data-commit",
            FROZEN_REAL_DATA_COMMIT,
            "--expect-tree-hash",
            tree_hash,
            "--expect-files",
            str(expect_files),
            "--out-dir",
            str(out_p3),
            "--i-understand-single-run",
            "--synthetic-test",
        ],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
    )
    assert proc_p3.returncode != 0
    assert not out_p3.exists()

    # Gate (a): missing --i-understand-single-run
    with pytest.raises(GateError, match="i-understand-single-run"):
        execute_matrix(
            repo_root=repo,
            data_commit=commit,
            expect_tree_hash=tree_hash,
            expect_files=expect_files,
            out_dir=tmp_path / "out_a",
            i_understand=False,
            synthetic_test=True,
        )

    # Gate (b): out_dir already exists
    existing_out = tmp_path / "existing_out"
    existing_out.mkdir()
    with pytest.raises(GateError, match="already exists"):
        execute_matrix(
            repo_root=repo,
            data_commit=commit,
            expect_tree_hash=tree_hash,
            expect_files=expect_files,
            out_dir=existing_out,
            i_understand=True,
            synthetic_test=True,
        )

    # Gate (e): wrong tree hash
    with pytest.raises(GateError, match="tree hash"):
        execute_matrix(
            repo_root=repo,
            data_commit=commit,
            expect_tree_hash="0" * 40,
            expect_files=expect_files,
            out_dir=tmp_path / "out_e",
            i_understand=True,
            synthetic_test=True,
        )

    # Gate (f): wrong file count
    with pytest.raises(GateError, match="file count"):
        execute_matrix(
            repo_root=repo,
            data_commit=commit,
            expect_tree_hash=tree_hash,
            expect_files=999,
            out_dir=tmp_path / "out_f",
            i_understand=True,
            synthetic_test=True,
        )

    # Gate (c): dirty working tree (checked when synthetic_test=False)
    (repo / "dirty.txt").write_text("dirty", encoding="utf-8")
    with pytest.raises(GateError, match="clean"):
        execute_matrix(
            repo_root=repo,
            data_commit=commit,
            expect_tree_hash=tree_hash,
            expect_files=expect_files,
            out_dir=tmp_path / "out_c",
            i_understand=True,
            synthetic_test=False,
        )
    (repo / "dirty.txt").unlink()

    # Gate (d): missing tag bt-v1 (checked when synthetic_test=False)
    _git(repo, "tag", "-d", "bt-v1")
    with pytest.raises(GateError, match="bt-v1"):
        execute_matrix(
            repo_root=repo,
            data_commit=commit,
            expect_tree_hash=tree_hash,
            expect_files=expect_files,
            out_dir=tmp_path / "out_d",
            i_understand=True,
            synthetic_test=False,
        )


def test_synthetic_matrix_end_to_end_and_determinism(tmp_path: Path) -> None:
    repo, commit, tree_hash, expect_files = _init_synthetic_repo(tmp_path, with_tag=True)
    titles_json = tmp_path / "titles.json"
    titles_json.write_text(json.dumps([TITLE_A, TITLE_B]), encoding="utf-8")

    out1 = tmp_path / "matrix_out_1"
    out2 = tmp_path / "matrix_out_2"

    execute_matrix(
        repo_root=repo,
        data_commit=commit,
        expect_tree_hash=tree_hash,
        expect_files=expect_files,
        out_dir=out1,
        i_understand=True,
        synthetic_test=True,
        titles_json=titles_json,
    )
    execute_matrix(
        repo_root=repo,
        data_commit=commit,
        expect_tree_hash=tree_hash,
        expect_files=expect_files,
        out_dir=out2,
        i_understand=True,
        synthetic_test=True,
        titles_json=titles_json,
    )

    run_files = sorted(p.name for p in (out1 / "runs").glob("*.json"))
    assert len(run_files) == 8

    md1 = (out1 / "report.md").read_text(encoding="utf-8")
    assert md1.startswith("SYNTHETIC — НЕ РЕЗУЛЬТАТ")
    assert str(tmp_path) not in md1
    assert "/home/" not in md1

    json1_bytes = (out1 / "report.json").read_bytes()
    json2_bytes = (out2 / "report.json").read_bytes()
    md1_bytes = (out1 / "report.md").read_bytes()
    md2_bytes = (out2 / "report.md").read_bytes()

    assert json1_bytes == json2_bytes
    assert md1_bytes == md2_bytes

    report = json.loads(json1_bytes.decode("utf-8"))
    assert len(report["sha256_manifest"]) == 64
    assert len(report["sha256_concat"]) == 64
    assert report["matches_expected_sha256"] is False
    run_m0 = json.loads((out1 / "runs" / "M0_43.json").read_text(encoding="utf-8"))
    assert run_m0["default_tracked_titles_count"] == 40
    assert run_m0["default_tracked_titles_intersection"] >= 0
    assert str(tmp_path) not in json1_bytes.decode("utf-8")
