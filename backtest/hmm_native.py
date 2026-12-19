"""Rust version of ``HMMRegimeDetector.calibrate`` for the backtest process (result-preserving).

In M1-ALL the HMM is trained from scratch for every candidate on every tick; in Python that
takes seconds per call on a 14-day history. ``src/`` and the bot keep the Python version.

Build (no dependencies; ``target/`` is git-ignored), from the repository root:

    mkdir -p backtest/hmm_rs/target
    rustc --edition 2021 -O -C panic=abort -C strip=symbols --crate-type cdylib \\
        -o backtest/hmm_rs/target/libhmm.so backtest/hmm_rs/hmm.rs

Without the library the run uses Python. With it, ``install()`` first compares both versions
bit for bit and raises if they differ, so a stale or miscompiled library cannot change a result.
"""

from __future__ import annotations

import ctypes
import logging
import math
import random
from pathlib import Path
from typing import Any

from src.analysis.algo_pack.hmm_regime import HMMParams, HMMRegimeDetector

logger = logging.getLogger("BacktestEngine")

LIB_PATH = Path(__file__).resolve().parent / "hmm_rs" / "target" / "libhmm.so"
_K = HMMRegimeDetector.N_STATES


def _state(det: HMMRegimeDetector) -> tuple[Any, ...]:
    p = det.params
    return (
        det._forward_probs, p.means, p.stds, p.pi, p.transition,
        p.n_observations, det.last_log_likelihood,
    )


class NativeHMM:
    """Replaces ``HMMRegimeDetector.calibrate`` with the Rust version while installed.

    Not filled in: ``_gamma`` and ``_xi_sum`` (used only inside the Python calibration).
    """

    def __init__(self, lib_path: Path = LIB_PATH) -> None:
        self._python = HMMRegimeDetector.calibrate
        self._fn = ctypes.CDLL(str(lib_path)).hmm_calibrate
        self._fn.restype = ctypes.c_int32
        self._fn.argtypes = [
            ctypes.POINTER(ctypes.c_double), ctypes.c_size_t, ctypes.c_size_t,
            ctypes.POINTER(ctypes.c_double), ctypes.POINTER(ctypes.c_double),
        ]

    def calibrate(
        self, det: HMMRegimeDetector, returns: list[float], max_iter: int | None = None
    ) -> HMMParams:
        n = len(returns)
        if n < det.MIN_OBSERVATIONS or not all(map(math.isfinite, returns)):
            return self._python(det, returns, max_iter)
        p = det.params
        params = (ctypes.c_double * (_K + _K * _K))(*p.pi, *(v for row in p.transition for v in row))
        out = (ctypes.c_double * (3 * _K + 1))()
        iters = det.MAX_ITER if max_iter is None else max_iter
        if self._fn((ctypes.c_double * n)(*returns), n, iters, params, out) != 0:
            return self._python(det, returns, max_iter)
        det._returns = returns
        det._forward_probs = out[:_K]
        det._alpha_last = out[:_K]
        p.means, p.stds = out[_K:2 * _K], out[2 * _K:3 * _K]
        p.pi = params[:_K]
        p.transition = [params[_K * (i + 1):_K * (i + 2)] for i in range(_K)]
        det.last_log_likelihood = out[3 * _K]
        p.n_observations = n
        return p

    def check(self) -> None:
        """Raise RuntimeError unless both versions agree bit for bit on fixed series."""
        rng = random.Random(20261219)
        for n, sigma in ((50, 0.03), (120, 0.004), (400, 0.01)):
            price, prices = 5.0, [5.0]
            for _ in range(n):
                price = max(0.5, price * (1 + rng.gauss(0, sigma)))
                prices.append(round(price, 2))
            returns = [math.log(b / a) for a, b in zip(prices, prices[1:])]
            expected, actual = HMMRegimeDetector(), HMMRegimeDetector()
            self._python(expected, returns)
            self.calibrate(actual, returns)
            if _state(expected) != _state(actual):
                raise RuntimeError(f"Rust HMM differs from Python (n={n}): rebuild {LIB_PATH.name}")

    def install(self) -> None:
        self.check()
        native = self

        def calibrate(
            det: HMMRegimeDetector, returns: list[float], max_iter: int | None = None
        ) -> HMMParams:
            return native.calibrate(det, returns, max_iter)

        HMMRegimeDetector.calibrate = calibrate  # type: ignore[method-assign]

    def uninstall(self) -> None:
        HMMRegimeDetector.calibrate = self._python  # type: ignore[method-assign]


def load() -> NativeHMM | None:
    """The Rust version, or None with a warning when the library is not built."""
    if not LIB_PATH.exists():
        logger.warning("Rust HMM is not built, using the slow Python version: %s", LIB_PATH)
        return None
    return NativeHMM(LIB_PATH)
