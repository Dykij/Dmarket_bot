"""The matrix on the second dataset: its own window, collected sales and fees, the signal cell."""

from __future__ import annotations

import csv
import gzip
import io
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from backtest import run_matrix as rm
from backtest.collected_data import load_collected_dir
from backtest.matrix_config import DATASETS
from backtest.synth_repo import git

V2 = DATASETS["data-v2"]
RUN = V2.min_run_id
TITLES = [f"Synthetic Skin {i:03d} (Field-Tested)" for i in range(33)]
SIGNAL = TITLES[0]
T_BUY = V2.warmup_end_ts + 300
T_EXIT = T_BUY + 168 * 3600
SHA = "a" * 64


def _gz(rows: list[list[Any]]) -> bytes:
    buf = io.StringIO()
    csv.writer(buf).writerows(rows)
    return gzip.compress(buf.getvalue().encode("utf-8"))


def _iso(ts: int) -> str:
    return datetime.fromtimestamp(ts, UTC).isoformat()


def _write_run(folder: Path, run_id: int, start: int, end: int, ticks: dict[int, dict[str, tuple[float, float]]],
               fee: str) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    tag = f"run{run_id}-a1"
    snap: list[list[Any]] = [["tick_ts", "recv_ts", "name", "best_ask", "best_bid", "ask_count", "bid_count"]]
    meta: list[list[Any]] = [["tick_ts", "status"]]
    for ts, quotes in ticks.items():
        meta.append([ts, "ok"])
        snap += [[ts, ts, name, ask, bid, 5, 5] for name, (ask, bid) in quotes.items()]
    (folder / f"snap_{tag}.csv.gz").write_bytes(_gz(snap))
    (folder / f"ticks_{tag}.csv.gz").write_bytes(_gz(meta))
    (folder / f"sales_{tag}.csv.gz").write_bytes(
        _gz([["name", "date", "price", "type"], [SIGNAL, start - 60, "10.00", "Offer"]]))
    fees = {"defaultFee": {"minAmount": 1, "fraction": "0.1"}, "reducedFees": [
        {"title": SIGNAL, "fraction": fee, "minPrice": 1, "maxPrice": 10_000_000, "expiresAt": T_EXIT + 10**7}]}
    (folder / f"fees_{tag}.json").write_text(json.dumps({"fees": fees, "fees_error": ""}), encoding="utf-8")
    (folder / f"run_{tag}.json").write_text(json.dumps({
        "run_id": str(run_id), "tag": tag, "exit_code": 0, "duration_s": 20700.0,
        "start_utc": _iso(start), "end_utc": _iso(end)}), encoding="utf-8")


@pytest.fixture(scope="module")
def v2_repo(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    """32 calm titles fall by exactly 10% in the week; SIGNAL is bought at 10 and sold at 9.60 (fee 2%)."""
    base = tmp_path_factory.mktemp("v2")
    repo = base / "repo"
    snaps = repo / "snapshots"
    calm = dict.fromkeys(TITLES[1:], (10.5, 9.5))
    fallen = dict.fromkeys(TITLES[1:], (9.45, 8.55))
    _write_run(snaps / "d1", RUN, V2.window_start_ts, V2.window_start_ts + 20700,
               {V2.window_start_ts + 300 * k: {**calm, SIGNAL: (10.4, 10.1)} for k in range(6)}, "0.02")
    _write_run(snaps / "d2", RUN + 1, T_BUY - 600, T_BUY + 20100, {T_BUY: {**calm, SIGNAL: (10.0, 14.0)}}, "0.02")
    _write_run(snaps / "d3", RUN + 2, T_EXIT - 600, T_EXIT + 20100, {T_EXIT: {**fallen, SIGNAL: (9.8, 9.6)}}, "0.02")
    repo.joinpath("x").write_text("x", encoding="utf-8")
    git(repo, "init")
    git(repo, "config", "user.name", "Test")
    git(repo, "config", "user.email", "test@example.com")
    git(repo, "add", ".")
    git(repo, "commit", "-m", "synthetic")
    titles = base / "titles.json"
    titles.write_text(json.dumps(TITLES), encoding="utf-8")
    return {"base": base, "snaps": snaps, "common": {
        "repo_root": repo, "data_commit": git(repo, "rev-parse", "HEAD"),
        "expect_tree_hash": git(repo, "rev-parse", "HEAD:snapshots"), "expect_files": 15,
        "i_understand": True, "synthetic_test": True, "titles_json": titles,
        "dataset": "data-v2", "window_end_ts": T_EXIT}}


def test_signal_cell_end_to_end(v2_repo: dict[str, Any]) -> None:
    """Net return 9.60 * 0.98 / 10 - 1 = -5.92%, market -10%: the example of the criteria, whole path."""
    out = v2_repo["base"] / "signal"
    man = rm.execute_cell(cell="M1_SIGNAL", out_dir=out, **v2_repo["common"])
    run = json.loads((out / "runs" / "M1_SIGNAL.json").read_text(encoding="utf-8"))
    assert run["no_capital_limit"] is True and run["buy_inverted"] is True
    assert [t["title"] for t in run["closed_trades"]] == [SIGNAL]
    trade = run["closed_trades"][0]
    assert trade["fee_rate"] == pytest.approx(0.02)  # the collected fee, not the default 10%
    assert trade["market_titles"] == 32
    assert trade["market_return"] == pytest.approx(-0.10)
    from backtest.signal_metrics import excess_return, net_return
    assert net_return(trade) == pytest.approx(-0.0592)
    assert excess_return(trade) == pytest.approx(0.0408)
    assert man["dataset"] == "data-v2" and man["window_end_ts"] == T_EXIT and man["visibility"] == "end"
    assert man["start_balance"] is None


def test_portfolio_cell_reads_the_collected_fees_too(v2_repo: dict[str, Any]) -> None:
    out = v2_repo["base"] / "wallet"
    rm.execute_cell(cell="M1_1000", out_dir=out, **v2_repo["common"])
    run = json.loads((out / "runs" / "M1_1000.json").read_text(encoding="utf-8"))
    assert run["no_capital_limit"] is False
    assert run["closed_trades"][0]["fee"] == pytest.approx(9.60 * 0.02)
    # A held item is marked with the fee of its title too: the only loss is 9.60 * 0.98 - 10.00 = -0.592
    assert run["max_drawdown"] == pytest.approx(0.000592)
    assert "market_return" not in run["closed_trades"][0]


def test_first_dataset_profile_is_the_old_behaviour() -> None:
    from backtest.snapshots import DEFAULT_MIN_RUN_ID, DEFAULT_WINDOW_END_TS, DEFAULT_WINDOW_START_TS

    v1 = DATASETS["data"]
    assert (v1.min_run_id, v1.window_start_ts, v1.window_end_ts, v1.warmup_end_ts) == (
        DEFAULT_MIN_RUN_ID, DEFAULT_WINDOW_START_TS, DEFAULT_WINDOW_END_TS, 1792673400)
    assert v1.collected is False and v1.buy_inverted is None
    assert V2.warmup_end_ts - V2.window_start_ts == v1.warmup_end_ts - v1.window_start_ts == 14 * 86400


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"window_end_ts": None}, "window-end-ts"),
        ({"window_end_ts": V2.warmup_end_ts}, "window-end-ts"),
        ({"dataset": "data", "visibility": "start", "window_end_ts": None}, "visibility"),
        ({"dataset": "data"}, "window-end-ts"),
        ({"synthetic_test": False}, "criteria"),
        ({"synthetic_test": False, "criteria_sha256": "xyz"}, "criteria"),
    ],
)
def test_gates_of_the_second_dataset(v2_repo: dict[str, Any], change: dict[str, Any], message: str) -> None:
    out = v2_repo["base"] / "never"
    with pytest.raises(rm.GateError, match=message):
        rm.execute_cell(cell="M1_SIGNAL", out_dir=out, **{**v2_repo["common"], **change})
    assert not out.exists()


def test_visibility_start_knows_a_sale_from_the_start_of_the_run(v2_repo: dict[str, Any]) -> None:
    sale = T_BUY - 600 - 60
    late, _, _ = load_collected_dir(v2_repo["snaps"], min_run_id=RUN)
    early, _, _ = load_collected_dir(v2_repo["snaps"], min_run_id=RUN, visibility="start")
    assert sale not in [s["date"] for s in late.sales_for(SIGNAL, at=T_BUY)]
    assert sale in [s["date"] for s in early.sales_for(SIGNAL, at=T_BUY)]
    with pytest.raises(ValueError, match="visibility"):
        load_collected_dir(v2_repo["snaps"], min_run_id=RUN, visibility="now")


def test_visibility_reaches_the_run(v2_repo: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    cmds: list[list[str]] = []
    real = rm.subprocess.check_call
    monkeypatch.setattr(rm.subprocess, "check_call", lambda cmd, **kw: cmds.append(cmd) or real(cmd, **kw))
    man = rm.execute_cell(cell="M1_SIGNAL", out_dir=v2_repo["base"] / "early", visibility="start", **v2_repo["common"])
    assert cmds[0][cmds[0].index("--visibility") + 1] == "start" == man["visibility"]


def test_command_line_reaches_the_cell(v2_repo: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}
    monkeypatch.setattr(rm, "execute_cell", lambda **kw: seen.update(kw) or {})
    c = v2_repo["common"]
    assert rm.main([
        "--cell", "M1_SIGNAL", "--dataset", "data-v2", "--window-end-ts", str(T_EXIT), "--visibility", "start",
        "--criteria-sha256", SHA, "--required-tag", "bt-sig-a", "--data-commit", c["data_commit"],
        "--expect-tree-hash", c["expect_tree_hash"], "--expect-files", "15", "--out-dir", "o",
        "--i-understand-single-run",
    ]) == 0
    assert (seen["dataset"], seen["window_end_ts"], seen["visibility"], seen["criteria_sha256"], seen["required_tag"]) \
        == ("data-v2", T_EXIT, "start", SHA, "bt-sig-a")
