"""Server files: one trading process, simulation only, and a setup script that hides secrets."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
REQUIRED = (
    "TELEGRAM_BOT_TOKEN",
    "TELEGRAM_ADMIN_IDS",
    "TELEGRAM_CHAT_ID",
    "DMARKET_PUBLIC_KEY",
    "DMARKET_SECRET_KEY",
)


def test_server_runs_only_the_panel_in_simulation() -> None:
    services = yaml.safe_load((ROOT / "docker-compose.vps.yml").read_text(encoding="utf-8"))["services"]

    assert list(services) == ["panel"]
    panel = services["panel"]
    assert panel["command"] == ["python", "-m", "src.telegram"]
    # A string: YAML `true` would reach the container as another spelling
    assert panel["environment"]["DRY_RUN"] == "true"
    assert panel["environment"]["DMARKET_DATA_DIR"] == "/app/data"
    assert "./data:/app/data" in panel["volumes"]


def _check(tmp_path: Path, env: str | None) -> subprocess.CompletedProcess[str]:
    script = tmp_path / "scripts" / "setup_server.sh"
    script.parent.mkdir()
    shutil.copy(ROOT / "scripts" / "setup_server.sh", script)
    if env is not None:
        (tmp_path / ".env").write_text(env, encoding="utf-8")
    return subprocess.run(["bash", str(script), "--check"], capture_output=True, text=True, timeout=30)


def test_check_accepts_a_filled_env(tmp_path: Path) -> None:
    result = _check(tmp_path, "".join(f"{name}=hidden-value\n" for name in REQUIRED))

    assert result.returncode == 0, result.stderr
    assert "hidden-value" not in result.stdout + result.stderr


def test_check_names_empty_and_example_settings_without_values(tmp_path: Path) -> None:
    env = (
        "TELEGRAM_BOT_TOKEN=your_telegram_bot_token_here\r\n"
        "TELEGRAM_ADMIN_IDS=\r\n"
        "TELEGRAM_CHAT_ID=hidden-value\r\n"
        "DMARKET_PUBLIC_KEY=hidden-value\r\n"
    )
    result = _check(tmp_path, env)

    assert result.returncode == 1
    for name in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_ADMIN_IDS", "DMARKET_SECRET_KEY"):
        assert name in result.stderr
    assert "TELEGRAM_CHAT_ID" not in result.stderr
    assert "hidden-value" not in result.stdout + result.stderr


def test_check_reports_a_missing_env_file(tmp_path: Path) -> None:
    result = _check(tmp_path, None)

    assert result.returncode == 1
    assert ".env" in result.stderr
