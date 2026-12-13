"""Audit 2026-12-13 (stage 2, HMM): scaled forward-backward + Baum-Welch."""

from __future__ import annotations

import itertools
import math
import random

import pytest

from src.analysis.algo_pack.hmm_regime import HMMRegimeDetector


def _brute_force_loglik(det: HMMRegimeDetector, xs: list[float]) -> float:
    K = det.N_STATES
    P = det.params
    total = 0.0
    for path in itertools.product(range(K), repeat=len(xs)):
        p = P.pi[path[0]] * det._emissions(xs[0])[path[0]]
        for t in range(1, len(xs)):
            p *= P.transition[path[t - 1]][path[t]] * det._emissions(xs[t])[path[t]]
        total += p
    return math.log(total)


def test_forward_backward_loglik_matches_brute_force() -> None:
    det = HMMRegimeDetector()
    xs = [0.01, -0.02, 0.004, -0.03, 0.02]
    assert det._forward_backward(xs) == pytest.approx(_brute_force_loglik(det, xs), rel=1e-9)
    for g in det._gamma:
        assert sum(g) == pytest.approx(1.0)


def _regime_series(seed: int = 7, n: int = 300) -> list[float]:
    rng = random.Random(seed)
    out = []
    for t in range(n):
        crisis = (t // 50) % 3 == 2
        out.append(rng.gauss(-0.02, 0.03) if crisis else rng.gauss(0.002, 0.008))
    return out


def test_em_likelihood_is_non_decreasing() -> None:
    xs = _regime_series()
    det = HMMRegimeDetector()
    det.calibrate(xs, max_iter=1)  # quartile init
    prev = det._forward_backward(xs)
    for _ in range(15):
        det._update_params(xs)
        ll = det._forward_backward(xs)
        assert ll >= prev - 1e-7
        prev = ll


def test_states_are_labelled_by_mean_and_rows_are_distributions() -> None:
    det = HMMRegimeDetector()
    det.calibrate(_regime_series())
    means = det.params.means
    assert means == sorted(means)
    for row in det.params.transition:
        assert all(v >= 0 for v in row) and sum(row) == pytest.approx(1.0)


def test_current_regime_in_a_crash_is_bearish() -> None:
    xs = _regime_series()[:100] + [-0.06, -0.05, -0.07, -0.05, -0.06]
    det = HMMRegimeDetector()
    det.calibrate(xs)
    assert det.current_regime().most_likely_state in ("CRISIS", "BEAR")


def test_vpin_shift_keeps_probabilities_valid() -> None:
    det = HMMRegimeDetector()
    det.calibrate(_regime_series())
    det.params.transition[3] = [0.10, 0.10, 0.01, 0.79]  # tiny RECOVERY mass (old code went negative)
    seen = []
    orig = det._result_from_probs

    def _spy(probs):
        seen.append(probs)
        return orig(probs)

    det._result_from_probs = _spy  # type: ignore[method-assign]
    det.update(0.001, vpin=1.0)
    assert all(p >= 0 for p in seen[-1]) and sum(seen[-1]) == pytest.approx(1.0)
