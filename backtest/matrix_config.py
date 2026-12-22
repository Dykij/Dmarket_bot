"""Constants of the official backtest matrix: cells, data commit, tags."""

from __future__ import annotations

from dataclasses import dataclass

from backtest.snapshots import DEFAULT_MIN_RUN_ID, DEFAULT_WINDOW_END_TS, DEFAULT_WINDOW_START_TS

MODES: tuple[str, ...] = ("M0", "M1", "M1-E3", "M1-S0")
BALANCES: tuple[float, ...] = (43.0, 1000.0)
FROZEN_REAL_DATA_COMMIT = "ed8c5f6d512bb9e59d7dba2b1857efcb286ed994"
EXPECTED_DATASET_SHA256 = "4f6bebccd28ed7cce9a3631a624ffa26d65499e0aa609a80777d85d5fe9526cd"
REQUIRED_TAG = "bt-v4"
CELLS: dict[str, tuple[str, float]] = {
    f"{mode}_{int(balance)}": (mode, balance) for mode in MODES for balance in BALANCES
}


@dataclass(frozen=True)
class DatasetProfile:
    """What the matrix must know about one collection: its runs, its window, how to read an inverted tick."""

    min_run_id: int
    window_start_ts: int
    warmup_end_ts: int  # no buys before it: the price history of the bot is filled first
    window_end_ts: int | None  # None: still collecting, must be given with --window-end-ts
    buy_inverted: bool | None  # None: run_matrix.BUY_INVERTED
    collected: bool  # sales_/fees_/run_ files exist and are used


_V2_START_TS = 1797703800  # 2026-12-19 18:10 UTC, first regular run; the 15-minute pilot before it is out
DATASETS: dict[str, DatasetProfile] = {
    "data": DatasetProfile(
        min_run_id=DEFAULT_MIN_RUN_ID,
        window_start_ts=DEFAULT_WINDOW_START_TS,
        warmup_end_ts=1792673400,
        window_end_ts=DEFAULT_WINDOW_END_TS,
        buy_inverted=None,
        collected=False,
    ),
    "data-v2": DatasetProfile(
        min_run_id=50521726132,
        window_start_ts=_V2_START_TS,
        warmup_end_ts=_V2_START_TS + 14 * 86400,  # the same 14 days as above
        window_end_ts=None,
        # Rule O3b hid offers on inverted ticks because before collector 1.3 the ask could be a P2P
        # offer the bot cannot buy. data-v2 is collected with includeP2p=False: such an ask is real.
        buy_inverted=True,
        collected=True,
    ),
}
