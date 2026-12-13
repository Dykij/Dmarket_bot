"""Audit 2026-12-13: the demand-strategy OBI z-score uses prior observations only."""

from __future__ import annotations

import statistics

from src.core.target_sniping import demand_strategy as ds


def test_z_score_excludes_current_observation(monkeypatch) -> None:
    title = "T"
    prior = [0.10, 0.12, 0.08, 0.11, 0.09]
    ds._obi_history[title] = list(prior)
    seen: list[tuple[float, list[float]]] = []
    real = ds.obi_z_score

    def _spy(cur: float, hist: list[float]) -> float | None:
        seen.append((cur, list(hist)))
        return real(cur, hist)

    monkeypatch.setattr(ds, "obi_z_score", _spy)
    try:
        ds.calculate_demand_score(title, ask_price=10.0, best_bid=9.9, bid_count=90, ask_count=10)
    finally:
        ds._obi_history.pop(title, None)
        ds._obi_ewma.pop(title, None)
    cur, hist = seen[0]
    assert hist == prior
    expected = round((cur - statistics.mean(prior)) / statistics.stdev(prior), 2)
    assert real(cur, hist) == expected and expected > 1.5
