"""Synthetic snapshot data repository for backtest harness tests and the GitHub Actions synth run.

O6/P4b (2026-12-08): moved from tests/backtest/test_run_matrix.py so the same synthetic data
can be built by a workflow job (``python -B -m backtest.synth_repo OUT_DIR``) and shared with
all cell jobs and with the Deck for aggregation. Two titles, 6 warmup ticks, one inverted
trading tick (buy) and one exit tick 168 h later. Not real data; never used for results.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import io
import json
import subprocess
import sys
from pathlib import Path

from backtest.snapshots import DEFAULT_MIN_RUN_ID, DEFAULT_WINDOW_START_TS

TITLE_A = "AK-47 | Redline (Field-Tested)"
TITLE_B = "AWP | Asiimov (Field-Tested)"


def git(cwd: Path, *args: str) -> str:
    proc = subprocess.run(
        ["/usr/bin/git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        check=True,
    )
    return proc.stdout.strip()


def make_synthetic_gz_pair() -> tuple[bytes, bytes]:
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


def init_synthetic_repo(tmp_path: Path, *, with_tag: bool = True) -> tuple[Path, str, str, int]:
    repo = tmp_path / "syn_repo"
    snap_dir = repo / "snapshots" / "batch1"
    snap_dir.mkdir(parents=True)
    git(repo, "init")
    git(repo, "config", "user.name", "Test")
    git(repo, "config", "user.email", "test@example.com")

    snap_gz, ticks_gz = make_synthetic_gz_pair()
    (snap_dir / f"snap_run{DEFAULT_MIN_RUN_ID}-a1.csv.gz").write_bytes(snap_gz)
    (snap_dir / f"ticks_run{DEFAULT_MIN_RUN_ID}-a1.csv.gz").write_bytes(ticks_gz)

    git(repo, "add", "snapshots")
    git(repo, "commit", "-m", "synthetic snapshots")
    if with_tag:
        git(repo, "tag", "bt-v3")

    commit = git(repo, "rev-parse", "HEAD")
    tree_hash = git(repo, "rev-parse", "HEAD:snapshots")
    return repo, commit, tree_hash, 2



def main(argv: list[str] | None = None) -> int:
    """Create OUT_DIR/syn_repo and OUT_DIR/synth.json (data_commit, tree_hash, files_count) + titles.json."""
    parser = argparse.ArgumentParser(description="Create the synthetic snapshot data repository")
    parser.add_argument("out_dir", type=Path)
    args = parser.parse_args(argv)
    args.out_dir.mkdir(parents=True, exist_ok=False)
    repo, commit, tree_hash, files_count = init_synthetic_repo(args.out_dir, with_tag=True)
    titles = args.out_dir / "titles.json"
    titles.write_text(json.dumps([TITLE_A, TITLE_B]), encoding="utf-8")
    info = {"repo": repo.name, "data_commit": commit, "tree_hash": tree_hash, "files_count": files_count}
    (args.out_dir / "synth.json").write_text(json.dumps(info, sort_keys=True, indent=2), encoding="utf-8")
    print(json.dumps(info, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
