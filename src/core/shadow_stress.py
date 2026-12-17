"""Stress scenarios for a shadow portfolio."""

from __future__ import annotations

import logging
import random
from dataclasses import dataclass
from typing import Any

from src.config import Config  # noqa: F401

logger = logging.getLogger("ShadowEngine")


# ─────────────────────────────────────────────
# Stress test scenarios
# ─────────────────────────────────────────────

@dataclass
class StressScenario:
    name: str
    price_multiplier: float  # apply to all prices
    competition_multiplier: float  # higher = more likely to lose item to competitor
    volatility_multiplier: float  # higher = more random price fluctuation
    description: str


STRESS_SCENARIOS = [
    StressScenario("normal", 1.0, 1.0, 1.0, "Normal market conditions"),
    StressScenario("bull_market", 1.15, 1.5, 1.2, "+15% prices, high competition"),
    StressScenario("bear_crash", 0.70, 0.5, 2.5, "-30% prices, extreme volatility"),
    StressScenario("low_liquidity", 0.95, 0.7, 0.5, "Holiday season, slow market"),
    StressScenario("tournament_hype", 1.25, 2.0, 1.5, "Major tournament price spike"),
    StressScenario("flash_crash", 0.50, 0.3, 3.0, "Flash crash, panic selling"),
]


def run_stress_test(
    base_candidates: list[dict[str, Any]],
    agg_prices: dict[str, Any],
    cycles: int = 30,
) -> dict[str, dict[str, Any]]:
    """
    Run the same candidates through all stress scenarios
    and compare results. Each scenario runs N cycles.
    """
    from src.core.shadow_engine import ShadowEngine  # that module re-exports this one

    results: dict[str, dict[str, Any]] = {}

    for scenario in STRESS_SCENARIOS:
        engine = ShadowEngine(initial_balance=100.0)

        # Apply scenario modifiers to agg_prices
        modified_agg = {}
        for title, agg in agg_prices.items():
            mod = dict(agg)
            mod["best_ask"] = (mod.get("best_ask", 0) or 0) * scenario.price_multiplier
            mod["best_bid"] = (mod.get("best_bid", 0) or 0) * scenario.price_multiplier
            modified_agg[title] = mod

        for cycle in range(cycles):
            # Add random volatility
            for title in modified_agg:
                vol = random.uniform(-0.05, 0.05) * scenario.volatility_multiplier
                modified_agg[title]["best_ask"] *= (1 + vol)
                modified_agg[title]["best_bid"] *= (1 + vol)

            engine.record_cycle(
                candidates=base_candidates,
                agg_prices=modified_agg,
                oracle_ok=True,
                cycle=cycle,
                max_buys=2,
                max_spend_per_cycle=10.0,
            )

        results[scenario.name] = {
            "description": scenario.description,
            **engine.get_portfolio_summary(),
        }

    return results
