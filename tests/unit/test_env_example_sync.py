"""Developer check: environment names read by src/ against the names listed in .env.example.

Reads the sources and .env.example only. The real .env is never opened, no value is checked or changed.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
READS = {"os.getenv", "os.environ.get"}

# Set by scripts, Docker or GitHub Actions, not by the owner in .env.
SERVICE_NAMES = {
    "DMARKET_DATA_DIR", "DMARKET_REPO", "DOTENV_PATH", "GITHUB_RUN_ID", "GITHUB_SHA",
    "TELEGRAM_BOT_LOG_FILE", "TELEGRAM_BOT_PID_FILE", "WATCHDOG_HEARTBEAT_FILE", "WATCHDOG_STATE_FILE",
}
# Settings that were missing from .env.example on 2026-12-31. The set may only shrink.
NOT_DOCUMENTED_YET = {
    "DRY_RUN_BALANCE_FALLBACK", "HEALTH_HOST", "HEALTH_PORT", "INVENTORY_SYNC_MAX_PAGES",
    "LIVE_SHADOW_ENABLED", "LOG_FILE_BACKUP_COUNT", "LOG_FILE_MAX_BYTES", "LOG_TO_FILE", "MONTE_CARLO_RUNS",
    "PUMP_BLACKLIST_SECONDS", "PUMP_THRESHOLD_PCT", "PUMP_WINDOW_SECONDS", "SCAN_INTERVAL_MAX_SECONDS",
    "SCAN_INTERVAL_MIN_SECONDS", "SHADOW_BALANCE", "SHADOW_MODE_ENABLED", "TELEGRAM_ADMIN_ID", "VAULT_ADDR",
    "VAULT_TOKEN",
}
# `_retention_days(name, ...)` gets its names as string constants; any other variable name hides a setting.
READS_BY_VARIABLE = ["src/core/target_sniping/scheduler.py"]


def _scan(files: dict[str, str]) -> tuple[set[str], set[str], list[str]]:
    """Names read directly, names known to src in any way (Config fields, string constants), reads by variable."""
    direct: set[str] = set()
    known: set[str] = set()
    by_variable: list[str] = []
    for rel, source in files.items():
        for node in ast.walk(ast.parse(source)):
            if rel == "src/config.py" and isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                known.add(node.target.id)
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                known.add(node.value)
            if isinstance(node, ast.Call) and node.args and ast.unparse(node.func) in READS:
                name = node.args[0]
            elif (isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Load)
                  and ast.unparse(node.value) == "os.environ"):
                name = node.slice
            else:
                continue
            if isinstance(name, ast.Constant) and isinstance(name.value, str):
                direct.add(name.value)
            else:
                by_variable.append(rel)
    return direct, known, by_variable


def _sources() -> dict[str, str]:
    return {p.relative_to(ROOT).as_posix(): p.read_text(encoding="utf-8") for p in (ROOT / "src").rglob("*.py")}


def _example_names() -> set[str]:
    """Commented-out settings count too: `# MAX_DRAWDOWN_PCT=15.0`."""
    return set(re.findall(r"\b([A-Z][A-Z0-9_]{2,})=", (ROOT / ".env.example").read_text(encoding="utf-8")))


def test_every_name_in_the_example_is_used_by_the_code() -> None:
    _, known, _ = _scan(_sources())
    assert sorted(_example_names() - known) == []


def test_every_setting_read_by_the_code_is_in_the_example() -> None:
    direct, _, by_variable = _scan(_sources())
    assert by_variable == READS_BY_VARIABLE
    assert direct - _example_names() == SERVICE_NAMES | NOT_DOCUMENTED_YET


def test_positive_control_sees_every_form_of_a_read() -> None:
    source = 'import os\nos.getenv("AAA")\nos.environ.get("BBB", "1")\nos.environ["CCC"]\nos.getenv(name)\n'
    direct, _, by_variable = _scan({"src/x.py": source + 'os.environ["DDD"] = "set, not read"\n'})
    assert direct == {"AAA", "BBB", "CCC"}
    assert by_variable == ["src/x.py"]
