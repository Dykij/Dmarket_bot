"""AST guard test ensuring target modules use src.utils.clock instead of direct time reads."""

from __future__ import annotations

import ast
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]

_CLOCK_MIGRATED_FILES = [
    "src/core/event_shield.py",
    "src/analysis/seasonal.py",
    "src/analysis/microstructure/volatility.py",
    "src/core/target_sniping/cycle_orchestrator.py",
    "src/core/target_sniping/inventory.py",
    "src/core/target_sniping/pricing.py",
    "src/core/target_sniping/execution.py",
    "src/core/target_sniping/position_guard.py",
    "src/core/target_sniping/resale_dry.py",
    "src/analytics/self_reflection.py",
    "src/core/sandbox_scenarios.py",
    "src/risk/risk_manager.py",
    "src/risk/pump_detector.py",
    "src/risk/liquidity_manager.py",
    "src/api/dmarket_api_client/fees.py",
    "src/api/dmarket_api_client/account.py",
    "src/db/price_history/history.py",
    "src/db/price_history/inventory.py",
    "src/db/price_history/low_fee.py",
    "src/db/price_history/targets.py",
    "src/db/price_history/asset_status.py",
    "src/db/price_history/analytics_logs.py",
]


def _find_direct_time_reads(source: str) -> list[tuple[int, str]]:
    tree = ast.parse(source)
    violations: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if not isinstance(func, ast.Attribute) or not isinstance(func.value, ast.Name):
            continue
        mod, attr = func.value.id, func.attr
        if mod in {"time", "_time"} and attr in {"time", "monotonic"}:
            violations.append((node.lineno, f"{mod}.{attr}()"))
        elif mod in {"time", "_time"} and attr in {"gmtime", "localtime"} and not node.args and not node.keywords:
            violations.append((node.lineno, f"{mod}.{attr}()"))
        elif mod == "datetime" and attr in {"now", "utcnow"}:
            violations.append((node.lineno, f"{mod}.{attr}()"))
        elif mod == "date" and attr == "today":
            violations.append((node.lineno, f"{mod}.{attr}()"))
    return violations


def test_no_direct_time_reads_in_migrated_files():
    all_violations: list[str] = []
    for rel_path in _CLOCK_MIGRATED_FILES:
        src = (_REPO_ROOT / rel_path).read_text(encoding="utf-8")
        for lineno, expr in _find_direct_time_reads(src):
            all_violations.append(f"{rel_path}:{lineno}: {expr}")
    assert all_violations == []


def test_positive_control_detects_time_time():
    sample = "import time\nx = time.time()\n"
    found = _find_direct_time_reads(sample)
    assert len(found) == 1
    assert found[0][1] == "time.time()"
