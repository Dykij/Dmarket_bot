"""backtest/hmm_native.py: the Rust calibration must equal the Python one bit for bit."""

from __future__ import annotations

import math
import os
import random
import shutil
import subprocess
from pathlib import Path

import pytest

from backtest import hmm_native
from src.analysis.algo_pack.hmm_regime import HMMRegimeDetector

SOURCE = Path(hmm_native.__file__).resolve().parent / "hmm_rs" / "hmm.rs"
PYTHON_CALIBRATE = HMMRegimeDetector.calibrate


@pytest.fixture(scope="module")
def native(tmp_path_factory: pytest.TempPathFactory) -> hmm_native.NativeHMM:
    rustc = shutil.which("rustc")
    if rustc is None:
        pytest.skip("rustc is not installed")
    tmp = tmp_path_factory.mktemp("hmm_rs")
    lib = tmp / "libhmm.so"
    env = {**os.environ, "ZIG_GLOBAL_CACHE_DIR": str(tmp), "ZIG_LOCAL_CACHE_DIR": str(tmp)}
    subprocess.run(
        [rustc, "--edition", "2021", "-O", "-C", "panic=abort", "-C", "strip=symbols",
         "--crate-type", "cdylib", "-o", str(lib), str(SOURCE)],
        check=True, cwd=tmp, env=env,
    )
    return hmm_native.NativeHMM(lib)


def _price_returns(rng: random.Random, n: int) -> list[float]:
    """Log returns of a price in whole cents, many of them exactly zero, as in price_history."""
    price = rng.uniform(0.6, 9.0)
    sigma = rng.choice([0.002, 0.01, 0.03])
    prices = [round(price, 2)]
    for _ in range(n):
        price = max(0.5, price * (1 + rng.gauss(0, sigma)))
        prices.append(round(price, 2))
    return [math.log(b / a) for a, b in zip(prices, prices[1:])]


def test_bit_identical_to_python(native: hmm_native.NativeHMM) -> None:
    rng = random.Random(11)
    series = [_price_returns(rng, n) for n in (50, 51, 60, 80, 99, 150, 151, 300, 301, 600) for _ in range(3)]
    series += [[0.0] * 60, [0.01] * 30 + [-0.01] * 30, [0.0] * 59 + [2.0], [1e-9] * 25 + [-5.0] * 25]
    for returns in series:
        expected, actual = HMMRegimeDetector(), HMMRegimeDetector()
        PYTHON_CALIBRATE(expected, returns)
        native.calibrate(actual, returns)
        assert hmm_native._state(actual) == hmm_native._state(expected)
        assert actual.current_regime() == expected.current_regime()
        assert actual.update(-0.02, vpin=0.8) == expected.update(-0.02, vpin=0.8)


def test_recalibration_and_max_iter_match(native: hmm_native.NativeHMM) -> None:
    rng = random.Random(5)
    expected, actual = HMMRegimeDetector(), HMMRegimeDetector()
    for max_iter in (0, 1, 7, None):  # the same detector: pi and transition carry over
        returns = _price_returns(rng, 90)
        PYTHON_CALIBRATE(expected, returns, max_iter)
        native.calibrate(actual, returns, max_iter)
        assert hmm_native._state(actual) == hmm_native._state(expected)


def test_short_series_stays_uncalibrated(native: hmm_native.NativeHMM) -> None:
    det = HMMRegimeDetector()
    native.calibrate(det, [0.01] * 49)
    assert det.params.n_observations == 0


def test_install_and_uninstall(native: hmm_native.NativeHMM) -> None:
    native.install()
    try:
        assert HMMRegimeDetector.calibrate is not PYTHON_CALIBRATE
    finally:
        native.uninstall()
    assert HMMRegimeDetector.calibrate is PYTHON_CALIBRATE


def test_different_result_stops_the_run(
    native: hmm_native.NativeHMM, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _drifted(det: HMMRegimeDetector, returns: list[float], max_iter: int | None = None) -> object:
        params = PYTHON_CALIBRATE(det, returns, max_iter)
        params.means[0] = math.nextafter(params.means[0], 1.0)
        return params

    monkeypatch.setattr(native, "_python", _drifted)
    with pytest.raises(RuntimeError, match="differs from Python"):
        native.install()
    assert HMMRegimeDetector.calibrate is PYTHON_CALIBRATE


def test_missing_library_falls_back_to_python(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(hmm_native, "LIB_PATH", tmp_path / "absent.so")
    assert hmm_native.load() is None
