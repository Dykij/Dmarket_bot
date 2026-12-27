"""Tests for backtest/run_matrix.py gates, synthetic matrix run, and determinism."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from backtest.run_matrix import (
    FROZEN_REAL_DATA_COMMIT,
    GateError,
    check_clean_working_tree,
    check_head_matches_tag,
    execute_matrix,
)
from backtest.synth_repo import TITLE_A, TITLE_B
from backtest.synth_repo import git as _git
from backtest.synth_repo import init_synthetic_repo as _init_synthetic_repo

REPO_ROOT = Path(__file__).resolve().parent.parent.parent


def test_unit_gates_c_and_d() -> None:
    check_clean_working_tree("")
    with pytest.raises(GateError, match="clean"):
        check_clean_working_tree(" M backtest/run_matrix.py\n")

    check_head_matches_tag("abc123", "abc123", "bt-v4")
    with pytest.raises(GateError, match="bt-v4"):
        check_head_matches_tag("abc123", None, "bt-v4")
    with pytest.raises(GateError, match="bt-v4"):
        check_head_matches_tag("abc123", "def456", "bt-v4")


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

    # Gate (d): missing tag bt-v4 (checked when synthetic_test=False)
    _git(repo, "tag", "-d", "bt-v4")
    with pytest.raises(GateError, match="bt-v4"):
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


# --- O6/P4 (2026-12-08): --cell and --aggregate-from -------------------------------------------

@pytest.fixture(scope="module")
def _cells_and_full(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path | str | int]:
    """One synthetic repo; the full matrix once and the 8 cells separately (as GitHub jobs would)."""
    from backtest.run_matrix import CELLS, execute_cell

    base = tmp_path_factory.mktemp("cells")
    repo, commit, tree_hash, expect_files = _init_synthetic_repo(base, with_tag=True)
    titles_json = base / "titles.json"
    titles_json.write_text(json.dumps([TITLE_A, TITLE_B]), encoding="utf-8")
    common = {
        "repo_root": repo,
        "data_commit": commit,
        "expect_tree_hash": tree_hash,
        "expect_files": expect_files,
        "i_understand": True,
        "synthetic_test": True,
    }
    execute_matrix(out_dir=base / "full", titles_json=titles_json, **common)
    cells_dir = base / "cells"
    cells_dir.mkdir()
    for cell in CELLS:
        execute_cell(cell=cell, out_dir=cells_dir / f"artifact-{cell}", titles_json=titles_json, **common)
    return {"base": base, "repo": repo, "commit": commit, "tree_hash": tree_hash,
            "expect_files": expect_files, "full": base / "full", "cells": cells_dir}


def _aggregate(ctx: dict, from_dir: Path, out_name: str) -> None:
    from backtest.run_matrix import aggregate_cells

    aggregate_cells(
        from_dir=from_dir,
        repo_root=ctx["repo"],
        data_commit=ctx["commit"],
        expect_tree_hash=ctx["tree_hash"],
        expect_files=ctx["expect_files"],
        out_dir=ctx["base"] / out_name,
        i_understand=True,
        synthetic_test=True,
    )


def test_aggregate_of_cells_equals_full_matrix(_cells_and_full: dict) -> None:
    """Отчёт, собранный из 8 отдельных ячеек, байт-в-байт равен отчёту последовательной матрицы."""
    import hashlib

    ctx = _cells_and_full
    _aggregate(ctx, ctx["cells"], "agg_ok")
    agg = ctx["base"] / "agg_ok"
    assert (agg / "report.json").read_bytes() == (ctx["full"] / "report.json").read_bytes()
    assert (agg / "report.md").read_bytes() == (ctx["full"] / "report.md").read_bytes()
    cells = json.loads((agg / "cells_manifest.json").read_text(encoding="utf-8"))
    assert [c["cell"] for c in cells] == ["M0_43", "M0_1000", "M1_43", "M1_1000",
                                          "M1-E3_43", "M1-E3_1000", "M1-S0_43", "M1-S0_1000"]
    for man in cells:
        jpath = ctx["cells"] / f"artifact-{man['cell']}" / "runs" / man["json_file"]
        assert man["json_sha256"] == hashlib.sha256(jpath.read_bytes()).hexdigest()
        assert man["code_tag"] == "SYNTHETIC" and man["synthetic_test"] is True
        assert man["elapsed_s"] >= 0 and man["sqlite_version"] and man["python_version"]


def test_matrix_report_shows_past_attempts_and_uncorrected_intervals(_cells_and_full: dict) -> None:
    from backtest.past_attempts import past_attempts

    report = json.loads((_cells_and_full["full"] / "report.json").read_text(encoding="utf-8"))
    md = (_cells_and_full["full"] / "report.md").read_text(encoding="utf-8")
    past = past_attempts()
    assert report["past_attempts"] == past
    assert f"Confirmed: `{past['confirmed']}` | Not confirmed: `{past['not_confirmed']}`. {past['note']}" in md
    for a in past["attempts"]:
        assert f"| {a['name']} | {a['date']} |" in md and a["source"] in md
    assert report["uncorrected_intervals"]["count"] == 64  # 8 cells x 4 fees x 2 exits
    rows = [line for line in md.splitlines() if line.startswith("| 0.") and line.endswith("] |")]
    assert len(rows) == 64
    assert "> Intervals in this report: `64`." in md and "without a correction" in md


def _copy_cells(ctx: dict, name: str) -> Path:
    import shutil

    dst = ctx["base"] / name
    shutil.copytree(ctx["cells"], dst)
    return dst


def test_aggregate_rejects_tampered_json(_cells_and_full: dict) -> None:
    ctx = _cells_and_full
    bad = _copy_cells(ctx, "bad_tamper")
    jpath = bad / "artifact-M1_43" / "runs" / "M1_43.json"
    jpath.write_bytes(jpath.read_bytes() + b" ")
    with pytest.raises(GateError, match="sha256 mismatch for M1_43.json"):
        _aggregate(ctx, bad, "agg_tamper")


def test_aggregate_rejects_missing_cell(_cells_and_full: dict) -> None:
    ctx = _cells_and_full
    bad = _copy_cells(ctx, "bad_missing")
    (bad / "artifact-M1-S0_1000" / "runs" / "M1-S0_1000.manifest.json").unlink()
    with pytest.raises(GateError, match="missing cells"):
        _aggregate(ctx, bad, "agg_missing")


def test_aggregate_rejects_duplicate_cell(_cells_and_full: dict) -> None:
    import shutil

    ctx = _cells_and_full
    bad = _copy_cells(ctx, "bad_dup")
    shutil.copytree(bad / "artifact-M0_43", bad / "artifact-M0_43-copy")
    with pytest.raises(GateError, match="duplicate manifest"):
        _aggregate(ctx, bad, "agg_dup")


def test_aggregate_rejects_identity_mismatch(_cells_and_full: dict) -> None:
    ctx = _cells_and_full
    bad = _copy_cells(ctx, "bad_identity")
    mpath = bad / "artifact-M0_1000" / "runs" / "M0_1000.manifest.json"
    man = json.loads(mpath.read_text(encoding="utf-8"))
    man["python_version"] = "0.0.0"
    mpath.write_text(json.dumps(man), encoding="utf-8")
    with pytest.raises(GateError, match="python_version differs between cells"):
        _aggregate(ctx, bad, "agg_identity")


def test_cell_unknown_name_and_cli_exclusive(tmp_path: Path) -> None:
    from backtest.run_matrix import execute_cell, main

    with pytest.raises(GateError, match="unknown cell"):
        execute_cell(
            cell="M9_43", repo_root=REPO_ROOT, data_commit="x", expect_tree_hash="y",
            expect_files=1, out_dir=tmp_path / "o", i_understand=True, synthetic_test=True,
        )
    with pytest.raises(SystemExit) as exc:
        main([
            "--cell", "M0_43", "--aggregate-from", str(tmp_path), "--data-commit", "x",
            "--expect-tree-hash", "y", "--expect-files", "1", "--out-dir", str(tmp_path / "o2"),
        ])
    assert exc.value.code == 2
    assert not (tmp_path / "o").exists() and not (tmp_path / "o2").exists()


# --- P4b (2026-12-08): --required-tag for the GitHub probe run; backtest/synth_repo CLI ---------

def test_probe_tag_gate_and_manifest(tmp_path: Path) -> None:
    """bt-v4-probe: ворота требуют именно этот тег на HEAD; в манифест пишется code_tag=bt-v4-probe."""
    from backtest.run_matrix import execute_cell

    repo, commit, tree_hash, expect_files = _init_synthetic_repo(tmp_path, with_tag=True)
    titles_json = tmp_path / "titles.json"
    titles_json.write_text(json.dumps([TITLE_A, TITLE_B]), encoding="utf-8")
    common = {
        "cell": "M0_43", "repo_root": repo, "data_commit": commit, "expect_tree_hash": tree_hash,
        "expect_files": expect_files, "i_understand": True, "synthetic_test": False,
        "titles_json": titles_json,
    }
    with pytest.raises(GateError, match="bt-v4-probe"):
        execute_cell(out_dir=tmp_path / "o1", required_tag="bt-v4-probe", **common)
    assert not (tmp_path / "o1").exists()
    with pytest.raises(GateError, match="required-tag must be one of"):
        execute_cell(out_dir=tmp_path / "o2", required_tag="bt-v3", **common)
    _git(repo, "tag", "bt-v4-probe")
    man = execute_cell(out_dir=tmp_path / "o3", required_tag="bt-v4-probe", **common)
    assert man["code_tag"] == "bt-v4-probe" and man["synthetic_test"] is False
    assert man["buy_inverted"] is False
    run_json = json.loads((tmp_path / "o3" / "runs" / "M0_43.json").read_text(encoding="utf-8"))
    assert run_json["buy_inverted"] is False
    assert man["code_head"] == commit


def test_aggregate_rejects_probe_cells(_cells_and_full: dict) -> None:
    ctx = _cells_and_full
    bad = _copy_cells(ctx, "bad_probe")
    for mpath in bad.rglob("*.manifest.json"):
        man = json.loads(mpath.read_text(encoding="utf-8"))
        man["code_tag"] = "bt-v4-probe"
        mpath.write_text(json.dumps(man), encoding="utf-8")
    with pytest.raises(GateError, match=r"code_tag of M\S+ != expected"):
        _aggregate(ctx, bad, "agg_probe")


def test_required_tag_cli_only_with_cell(tmp_path: Path) -> None:
    from backtest.run_matrix import main

    rc = main([
        "--required-tag", "bt-v4-probe", "--data-commit", "x", "--expect-tree-hash", "y",
        "--expect-files", "1", "--out-dir", str(tmp_path / "o"), "--i-understand-single-run",
    ])
    assert rc == 2 and not (tmp_path / "o").exists()


def test_buy_inverted_off_in_cell_config() -> None:
    from backtest.run_matrix import BUY_INVERTED, MANIFEST_IDENTITY_KEYS

    assert BUY_INVERTED is False
    assert "buy_inverted" in MANIFEST_IDENTITY_KEYS


def test_cell_rejects_run_without_no_buy_inverted_flag(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Если --no-buy-inverted не дошёл до run_one, ячейка не пишет манифест с buy_inverted=False."""
    import backtest.run_matrix as rm

    repo, commit, tree_hash, expect_files = _init_synthetic_repo(tmp_path, with_tag=True)
    titles_json = tmp_path / "titles.json"
    titles_json.write_text(json.dumps([TITLE_A, TITLE_B]), encoding="utf-8")
    real_run_cell = rm._run_cell

    def run_cell_without_flag(**kwargs: Any) -> dict[str, Any]:
        monkeypatch.setattr(rm, "BUY_INVERTED", True)
        try:
            return real_run_cell(**kwargs)
        finally:
            monkeypatch.setattr(rm, "BUY_INVERTED", False)

    monkeypatch.setattr(rm, "_run_cell", run_cell_without_flag)
    with pytest.raises(GateError, match=r"Gate \(buy_inverted\) failed: run JSON has True"):
        rm.execute_cell(
            cell="M0_43", repo_root=repo, data_commit=commit, expect_tree_hash=tree_hash,
            expect_files=expect_files, out_dir=tmp_path / "o", i_understand=True,
            titles_json=titles_json,
        )
    assert not list((tmp_path / "o" / "runs").glob("*.manifest.json"))


def test_aggregate_rejects_buy_inverted_mismatch(_cells_and_full: dict) -> None:
    ctx = _cells_and_full
    bad = _copy_cells(ctx, "bad_buy_inverted")
    jpath = bad / "artifact-M1_43" / "runs" / "M1_43.json"
    run = json.loads(jpath.read_text(encoding="utf-8"))
    run["buy_inverted"] = True
    jpath.write_text(json.dumps(run), encoding="utf-8")
    mpath = jpath.with_name("M1_43.manifest.json")
    man = json.loads(mpath.read_text(encoding="utf-8"))
    man["json_sha256"] = hashlib.sha256(jpath.read_bytes()).hexdigest()
    mpath.write_text(json.dumps(man), encoding="utf-8")
    with pytest.raises(GateError, match="buy_inverted of M1_43 run JSON != manifest"):
        _aggregate(ctx, bad, "agg_buy_inverted")


def test_synth_repo_cli(tmp_path: Path) -> None:
    from backtest.synth_repo import main

    out = tmp_path / "synth"
    assert main([str(out)]) == 0
    info = json.loads((out / "synth.json").read_text(encoding="utf-8"))
    repo = out / info["repo"]
    assert info["data_commit"] == _git(repo, "rev-parse", "HEAD")
    assert info["tree_hash"] == _git(repo, "rev-parse", "HEAD:snapshots")
    assert info["files_count"] == 2
    assert json.loads((out / "titles.json").read_text(encoding="utf-8")) == [TITLE_A, TITLE_B]
    with pytest.raises(FileExistsError):
        main([str(out)])


# --- Stage 2 (2026-12-13): bt-s2-before/after tags and the extra M1-ALL_1000 cell -----------------

def test_stage2_tags_and_extra_cell_are_single_cell_only(tmp_path: Path) -> None:
    """Новые теги и ячейка M1-ALL_1000 доступны только через --cell; матрица из 8 ячеек не меняется."""
    from backtest.run_matrix import CELL_TAGS, CELLS, EXTRA_CELLS, main

    assert len(CELLS) == 8 and "M1-ALL_1000" not in CELLS
    assert EXTRA_CELLS == {"M1-ALL_1000": ("M1-ALL", 1000.0), "M1_SIGNAL": ("M1", None)}
    assert not set(EXTRA_CELLS) & set(CELLS)
    assert {"bt-s2-before", "bt-s2-after"} <= set(CELL_TAGS)
    # without --cell a stage-2 tag is rejected by the gate (rc=2), nothing is written
    rc = main([
        "--required-tag", "bt-s2-after", "--data-commit", "x", "--expect-tree-hash", "y",
        "--expect-files", "1", "--out-dir", str(tmp_path / "o"),
    ])
    assert rc == 2
    assert not (tmp_path / "o").exists()
