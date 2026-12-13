"""
hmm_regime.py — Hidden Markov Model Regime Detection for DMarket.

Source: Hamilton (1989) "A New Approach to the Economic Analysis of Nonstationary
        Time Series and the Business Cycle"
        Rugarch / arXiv regime switching models

The HMM models market as transitioning between hidden states:
  - BULL:   low volatility, positive drift (trending up)
  - BEAR:   high volatility, negative drift (trending down)
  - CRISIS: extreme volatility, large negative moves
  - RECOVERY: transitioning from crisis to normal

Each state has:
  - Emission distribution: N(μ, σ²) for returns
  - Transition probabilities: P(state_j | state_i)

Applications in DMarket:
  - Adapt trading parameters per regime
  - Risk management: reduce exposure in CRISIS state
  - Entry timing: accumulate in RECOVERY, distribute in BULL top

Complexity: O(N * K²) for Viterbi decoding, O(N * K²) for Baum-Welch
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from enum import IntEnum

logger = logging.getLogger("HMMRegime")


class MarketState(IntEnum):
    """Hidden market states (ordered by typical regime)."""
    CRISIS = 0
    BEAR = 1
    RECOVERY = 2
    BULL = 3


@dataclass
class HMMParams:
    """Calibrated HMM parameters."""
    # Transition matrix K x K (K=4 states)
    # T[i][j] = P(state_j at t+1 | state_i at t)
    transition: list[list[float]] = field(default_factory=lambda: [
        [0.85, 0.10, 0.05, 0.00],  # CRISIS →
        [0.05, 0.80, 0.15, 0.00],  # BEAR →
        [0.00, 0.05, 0.80, 0.15],  # RECOVERY →
        [0.00, 0.00, 0.10, 0.90],  # BULL →
    ])

    # Emission parameters: μ[state], σ[state]
    means: list[float] = field(default_factory=lambda: [
        -0.005,  # CRISIS: large negative drift
        -0.001,  # BEAR: slight negative drift
        0.002,   # RECOVERY: slight positive drift
        0.005,   # BULL: positive drift
    ])

    stds: list[float] = field(default_factory=lambda: [
        0.030,   # CRISIS: high volatility
        0.015,   # BEAR: moderate volatility
        0.012,   # RECOVERY: moderate-low volatility
        0.008,   # BULL: low volatility
    ])

    # Initial state probabilities
    pi: list[float] = field(default_factory=lambda: [0.05, 0.20, 0.25, 0.50])

    n_states: int = 4
    n_observations: int = 0


@dataclass
class RegimeResult:
    """HMM regime detection result."""
    current_state: MarketState = MarketState.BULL
    state_probabilities: list[float] = field(default_factory=lambda: [0.0, 0.0, 0.0, 1.0])
    most_likely_state: str = "BULL"
    state_confidence: float = 0.0
    transition_recommendation: str = ""  # suggested parameter adjustments
    expected_drift: float = 0.0
    expected_volatility: float = 0.0


class HMMRegimeDetector:
    """
    Hidden Markov Model regime detector.

    Uses Baum-Welch (EM, scaled forward-backward) for calibration and forward filtering
    for the current state (no Viterbi decoding).

    Typical usage:
        hmm = HMMRegimeDetector()
        hmm.calibrate(returns)
        result = hmm.update(new_return)
        # Adapt trading parameters based on result.current_state
    """

    MIN_OBSERVATIONS: int = 50
    N_STATES: int = 4
    MAX_ITER: int = 100

    def __init__(self) -> None:
        self.params: HMMParams = HMMParams()
        self._forward_probs: list[float] = [0.25] * self.N_STATES
        self._returns: list[float] = []
        self._gamma: list[list[float]] = []
        self._xi_sum: list[list[float]] = []
        self._alpha_last: list[float] = [0.25] * self.N_STATES
        self.last_log_likelihood: float = float("-inf")

    def calibrate(
        self,
        returns: list[float],
        max_iter: int | None = None,
    ) -> HMMParams:
        """
        Calibrate HMM parameters using Baum-Welch (EM algorithm).

        Args:
            returns: Log return series.
            max_iter: Maximum EM iterations.

        Returns:
            Calibrated HMMParams.
        """
        if max_iter is None:
            max_iter = self.MAX_ITER

        n = len(returns)
        if n < self.MIN_OBSERVATIONS:
            logger.warning(
                f"[HMM] Insufficient data: {n} < {self.MIN_OBSERVATIONS}"
            )
            return self.params

        self._returns = returns

        # Initialize parameters from data quartiles
        sorted_rets = sorted(returns)
        q1 = sorted_rets[n // 4]
        q3 = sorted_rets[3 * n // 4]

        # State means from quartiles
        self.params.means = [
            sorted_rets[n // 10],          # CRISIS: bottom 10%
            q1,                            # BEAR: 25th percentile
            q3,                            # RECOVERY: 75th percentile
            sorted_rets[9 * n // 10],      # BULL: top 10%
        ]

        # State stds (estimated from local data)
        for s in range(self.N_STATES):
            threshold_low = self.params.means[s] - 0.01
            threshold_high = self.params.means[s] + 0.01
            local = [r for r in returns if threshold_low <= r <= threshold_high]
            if len(local) > 5:
                mean_local = sum(local) / len(local)
                var_local = sum((r - mean_local) ** 2 for r in local) / len(local)
                self.params.stds[s] = max(0.001, math.sqrt(var_local))
            else:
                self.params.stds[s] = 0.01

        # EM iterations (Baum-Welch, scaled forward-backward). Audit 2026-12-13: the old loop
        # ran a forward pass only, used filtered probabilities as posteriors, double-counted
        # transitions and smoothed the M-step, so the likelihood was not monotone.
        prev_ll = float('-inf')
        for iteration in range(max_iter):
            # E-step
            log_likelihood = self._forward_backward(returns)
            if iteration > 0 and abs(log_likelihood - prev_ll) < 1e-6:
                logger.info(f"[HMM] Converged after {iteration + 1} iterations")
                break
            # M-step
            self._update_params(returns)
            prev_ll = log_likelihood

        # Final E-step with the final parameters, then label states by mean (ascending:
        # CRISIS, BEAR, RECOVERY, BULL) — EM can swap them during the iterations.
        self.last_log_likelihood = self._forward_backward(returns)
        self._sort_states_by_mean()
        # Online filtering continues from the filtered distribution at the last observation.
        self._forward_probs = list(self._alpha_last)

        logger.info(
            f"[HMM] Calibrated: means={[f'{m:.4f}' for m in self.params.means]} "
            f"stds={[f'{s:.4f}' for s in self.params.stds]}"
        )

        self.params.n_observations = len(returns)
        return self.params

    def current_regime(self) -> RegimeResult:
        """Regime from the current filtered distribution (no new observation)."""
        if self.params.n_observations < self.MIN_OBSERVATIONS:
            return RegimeResult()
        return self._result_from_probs(self._forward_probs)

    def _sort_states_by_mean(self) -> None:
        order = sorted(range(self.N_STATES), key=lambda k: self.params.means[k])
        if order == list(range(self.N_STATES)):
            return
        P = self.params
        P.means = [P.means[k] for k in order]
        P.stds = [P.stds[k] for k in order]
        P.pi = [P.pi[k] for k in order]
        P.transition = [[P.transition[i][j] for j in order] for i in order]
        self._alpha_last = [self._alpha_last[k] for k in order]
        self._gamma = [[g[k] for k in order] for g in self._gamma]

    def _emissions(self, x: float) -> list[float]:
        out = []
        for s in range(self.N_STATES):
            mu = self.params.means[s]
            sigma = max(self.params.stds[s], 1e-6)
            z = (x - mu) / sigma
            out.append(max(math.exp(-0.5 * z * z) / (sigma * math.sqrt(2 * math.pi)), 1e-300))
        return out

    def update(self, new_return: float, vpin: float = 0.0) -> RegimeResult:
        """
        Update regime probabilities with new observation.

        Uses running forward probabilities (online Viterbi-like).

        Args:
            new_return: Latest log return.
            vpin: VPIN toxicity level [0, 1]. v17.7: If vpin > 0.6,
                  shifts transition probabilities toward CRISIS/BEAR.

        Returns:
            RegimeResult with current state assessment.
        """
        # FIX C3: Check calibration state, not n_states (which is always 4)
        if self.params.n_observations < self.MIN_OBSERVATIONS:
            return RegimeResult()

        # v17.7: HMM + VPIN integration — adjust transition probabilities
        # When VPIN is high (toxic flow), increase probability of transitioning
        # to CRISIS/BEAR states, even if price is rising
        transition = self.params.transition
        if vpin > 0.6:
            # Boost transitions to bearish states (indices 0=CRISIS, 1=BEAR)
            vpin_shift = min(0.3, (vpin - 0.6) * 0.75)  # max 30% shift
            transition = [row[:] for row in transition]  # copy
            for i in range(self.N_STATES):
                # Shift probability mass from RECOVERY/BULL to CRISIS/BEAR
                # Audit 2026-12-13: take the same fraction from each bullish state (the old
                # fixed 0.4/0.6 split could drive a probability below zero); row sum kept.
                take_rec = vpin_shift * transition[i][2]
                take_bull = vpin_shift * transition[i][3]
                moved = take_rec + take_bull
                transition[i][2] -= take_rec   # RECOVERY
                transition[i][3] -= take_bull  # BULL
                transition[i][0] += moved * 0.4  # CRISIS
                transition[i][1] += moved * 0.6  # BEAR

        # Compute emission probabilities for each state
        emissions = []
        for s in range(self.N_STATES):
            mu = self.params.means[s]
            sigma = max(self.params.stds[s], 1e-6)
            # Gaussian emission probability
            z = (new_return - mu) / sigma
            emit = math.exp(-0.5 * z * z) / (sigma * math.sqrt(2 * math.pi))
            emissions.append(max(emit, 1e-10))

        # Forward update: α_j = emit_j * Σ_i (α_i * T_ij)
        new_forward = []
        for j in range(self.N_STATES):
            alpha_j = 0.0
            for i in range(self.N_STATES):
                alpha_j += self._forward_probs[i] * transition[i][j]
            alpha_j *= emissions[j]
            new_forward.append(alpha_j)

        # Normalize
        total = sum(new_forward)
        if total > 0:
            self._forward_probs = [f / total for f in new_forward]
        else:
            self._forward_probs = [1.0 / self.N_STATES] * self.N_STATES

        return self._result_from_probs(self._forward_probs)

    def _result_from_probs(self, probs: list[float]) -> RegimeResult:
        max_prob = max(probs)
        max_idx = probs.index(max_prob)
        state_names = ["CRISIS", "BEAR", "RECOVERY", "BULL"]
        current_state = MarketState(max_idx)
        expected_drift = sum(probs[s] * self.params.means[s] for s in range(self.N_STATES))
        expected_vol = math.sqrt(max(0.0, sum(
            probs[s] * (self.params.stds[s] ** 2 + self.params.means[s] ** 2)
            for s in range(self.N_STATES)
        ) - expected_drift ** 2))
        return RegimeResult(
            current_state=current_state,
            state_probabilities=list(probs),
            most_likely_state=state_names[max_idx],
            state_confidence=round(max_prob, 4),
            transition_recommendation=self._get_recommendation(current_state),
            expected_drift=round(expected_drift, 6),
            expected_volatility=round(expected_vol, 6),
        )

    def _forward_backward(self, returns: list[float]) -> float:
        """Scaled forward-backward (Rabiner 1989). Returns the log-likelihood.

        Stores posteriors gamma[t][i] = P(s_t=i | all data), expected transition counts
        self._xi_sum[i][j] = Σ_t P(s_t=i, s_t+1=j | all data), and the filtered
        distribution at the last observation (self._alpha_last).
        """
        n = len(returns)
        K = self.N_STATES
        A = self.params.transition
        emit = [self._emissions(x) for x in returns]

        alpha: list[list[float]] = []
        scale: list[float] = []
        prev: list[float] | None = None
        for t in range(n):
            if prev is None:
                a = [self.params.pi[j] * emit[t][j] for j in range(K)]
            else:
                a = [sum(prev[i] * A[i][j] for i in range(K)) * emit[t][j] for j in range(K)]
            c = sum(a) or 1e-300
            a = [v / c for v in a]
            alpha.append(a)
            scale.append(c)
            prev = a

        beta = [[1.0] * K for _ in range(n)]
        for t in range(n - 2, -1, -1):
            nxt = beta[t + 1]
            e = emit[t + 1]
            c = scale[t + 1]
            beta[t] = [sum(A[i][j] * e[j] * nxt[j] for j in range(K)) / c for i in range(K)]

        self._gamma = []
        for t in range(n):
            g = [alpha[t][i] * beta[t][i] for i in range(K)]
            tot = sum(g) or 1e-300
            self._gamma.append([v / tot for v in g])

        xi_sum = [[0.0] * K for _ in range(K)]
        for t in range(n - 1):
            e = emit[t + 1]
            c = scale[t + 1]
            for i in range(K):
                ai = alpha[t][i]
                for j in range(K):
                    xi_sum[i][j] += ai * A[i][j] * e[j] * beta[t + 1][j] / c
        self._xi_sum = xi_sum
        self._alpha_last = list(alpha[-1])
        return sum(math.log(c) for c in scale)

    def _update_params(self, returns: list[float]) -> None:
        """M-step (Baum-Welch): pi, transition, Gaussian means and stds from posteriors."""
        n = len(returns)
        K = self.N_STATES
        gamma = self._gamma

        self.params.pi = list(gamma[0])

        for i in range(K):
            denom = sum(gamma[t][i] for t in range(n - 1))
            row = self._xi_sum[i]
            if denom > 1e-12:
                self.params.transition[i] = [row[j] / denom for j in range(K)]
                total = sum(self.params.transition[i])
                if total > 0:
                    self.params.transition[i] = [v / total for v in self.params.transition[i]]

        for s in range(K):
            w_total = sum(gamma[t][s] for t in range(n))
            if w_total > 1e-10:
                mean = sum(gamma[t][s] * returns[t] for t in range(n)) / w_total
                var = sum(gamma[t][s] * (returns[t] - mean) ** 2 for t in range(n)) / w_total
                self.params.means[s] = mean
                self.params.stds[s] = max(0.001, math.sqrt(max(0.0, var)))

    def _get_recommendation(self, state: MarketState) -> str:
        """Get parameter adjustment recommendation for current state."""
        recommendations = {
            MarketState.CRISIS: (
                "REDUCE_EXPOSURE: increase min_spread by 50%, "
                "reduce max_position by 70%, activate drawdown freeze"
            ),
            MarketState.BEAR: (
                "CAUTIOUS: increase min_spread by 20%, "
                "reduce max_position by 30%, tighten stop-loss"
            ),
            MarketState.RECOVERY: (
                "GRADUAL_ACCUMULATION: normal min_spread, "
                "slightly increase max_position, relaxed stop-loss"
            ),
            MarketState.BULL: (
                "OPTIMISTIC: slightly tighter min_spread, "
                "normal position sizing, wider take-profit"
            ),
        }
        return recommendations.get(state, "HOLD: no adjustment")

    def get_state(self) -> dict:
        """Get current state for diagnostics."""
        return {
            "state_probs": [round(p, 4) for p in self._forward_probs],
            "most_likely": self._forward_probs.index(max(self._forward_probs)),
            "means": [round(m, 4) for m in self.params.means],
            "stds": [round(s, 4) for s in self.params.stds],
        }


# ══════════════════════════════════════════════════════════════════════
# Self-check
# ══════════════════════════════════════════════════════════════════════

def _demo() -> None:
    """Quick self-check for HMM regime detection."""
    import random
    random.seed(42)

    # Simulate regime-switching returns
    returns = []
    regime_sequence = []
    current_regime = 3  # start in BULL

    regime_params = {
        0: (-0.005, 0.030),  # CRISIS
        1: (-0.001, 0.015),  # BEAR
        2: (0.002, 0.012),   # RECOVERY
        3: (0.005, 0.008),   # BULL
    }

    for _ in range(200):
        mu, sigma = regime_params[current_regime]
        r = random.gauss(mu, sigma)
        returns.append(r)
        regime_sequence.append(current_regime)

        # Random regime transition
        if random.random() < 0.05:
            current_regime = random.randint(0, 3)

    hmm = HMMRegimeDetector()
    params = hmm.calibrate(returns)

    print(f"[HMM] Calibrated means: {[f'{m:.4f}' for m in params.means]}")
    print(f"[HMM] Calibrated stds: {[f'{s:.4f}' for s in params.stds]}")

    # Test online update
    result = hmm.update(0.01)  # positive return
    print(f"[HMM] After +1% return: {result.most_likely_state} (conf={result.state_confidence:.2f})")
    print(f"[HMM] Recommendation: {result.transition_recommendation}")

    result2 = hmm.update(-0.03)  # negative return
    print(f"[HMM] After -3% return: {result2.most_likely_state} (conf={result2.state_confidence:.2f})")

    # Sanity checks
    assert len(params.means) == 4, "Should have 4 states"
    assert all(0 < s < 0.1 for s in params.stds), "Stds should be reasonable"
    assert result.most_likely_state in ("CRISIS", "BEAR", "RECOVERY", "BULL")
    print("[HMM] Self-check PASSED")


if __name__ == "__main__":
    _demo()
