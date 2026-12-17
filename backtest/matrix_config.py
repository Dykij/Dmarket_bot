"""Constants of the official backtest matrix: cells, data commit, tags."""

from __future__ import annotations

MODES: tuple[str, ...] = ("M0", "M1", "M1-E3", "M1-S0")
BALANCES: tuple[float, ...] = (43.0, 1000.0)
FROZEN_REAL_DATA_COMMIT = "ed8c5f6d512bb9e59d7dba2b1857efcb286ed994"
EXPECTED_DATASET_SHA256 = "4f6bebccd28ed7cce9a3631a624ffa26d65499e0aa609a80777d85d5fe9526cd"
REQUIRED_TAG = "bt-v4"
CELLS: dict[str, tuple[str, float]] = {
    f"{mode}_{int(balance)}": (mode, balance) for mode in MODES for balance in BALANCES
}
