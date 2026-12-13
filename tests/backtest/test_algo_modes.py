"""Exploratory backtest modes M1-ALL / M1-ALLC: algorithm flags reach the isolated env."""

from pathlib import Path

from backtest.run_one import ALGO_FLAGS_ALL, ALGO_MODES, build_isolated_env


def test_m1_all_sets_algorithm_flags_without_composite(tmp_path: Path) -> None:
    env = build_isolated_env(tmp_path, tmp_path / "data", mode="M1-ALL")
    for flag in ALGO_FLAGS_ALL:
        assert env[flag] == "true"
    assert "COMPOSITE_SCORE_ENABLED" not in env
    assert env["PRICE_HISTORY_RECORDING_ENABLED"] == "true"
    assert env["DRY_RUN"] == "true"


def test_m1_allc_adds_composite(tmp_path: Path) -> None:
    env = build_isolated_env(tmp_path, tmp_path / "data", mode="M1-ALLC")
    assert env["COMPOSITE_SCORE_ENABLED"] == "true"
    assert env["STRICT_MICROSTRUCTURE_FILTERS"] == "true"


def test_regular_modes_leave_algorithm_flags_at_defaults(tmp_path: Path) -> None:
    for mode in ("M0", "M1", "M1-E3", "M1-S0"):
        env = build_isolated_env(tmp_path, tmp_path / "data", mode=mode)
        assert not any(flag in env for flag in ALGO_MODES["M1-ALLC"])
