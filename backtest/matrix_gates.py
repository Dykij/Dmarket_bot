"""Checks before a backtest matrix starts: clean tree, tag, data."""

from __future__ import annotations

import subprocess
from pathlib import Path

from backtest.matrix_config import FROZEN_REAL_DATA_COMMIT, REQUIRED_TAG
from backtest.snapshots import identify_git_dataset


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
    required_tag: str = REQUIRED_TAG,
) -> tuple[str, str, list[str]]:
    """Run gates (p.3) and (a)-(f) BEFORE reading any snapshot contents."""
    if synthetic_test and data_commit == FROZEN_REAL_DATA_COMMIT:
        raise GateError("Gate (synthetic): --synthetic-test cannot be used with frozen real data commit")

    if not i_understand:
        raise GateError("Gate (a) failed: --i-understand-single-run is required")

    if out_dir.exists():
        raise GateError(f"Gate (b) failed: --out-dir already exists ({out_dir.name})")

    head_sha = _git_output(repo_root, ["rev-parse", "HEAD"])
    tag_name = "SYNTHETIC" if synthetic_test else required_tag

    if not synthetic_test:
        status_out = subprocess.check_output(
            ["/usr/bin/git", "status", "--porcelain"],
            cwd=str(repo_root),
            text=True,
        )
        check_clean_working_tree(status_out)

        tag_proc = subprocess.run(
            ["/usr/bin/git", "rev-parse", f"{required_tag}^{{commit}}"],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
        )
        tag_sha = tag_proc.stdout.strip() if tag_proc.returncode == 0 else None
        check_head_matches_tag(head_sha, tag_sha, required_tag)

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
