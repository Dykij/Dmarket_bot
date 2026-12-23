"""Errors of the panel start are in the log file the launcher script points to (2026-12-23)."""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parents[2]


def _start(tmp_path: Path, data_dir: Path, token: str = "") -> tuple[int, str]:
    """Run the module that the launcher script runs. Without a valid token it stays off the network."""
    script = (ROOT / "scripts" / "start_telegram_bot.sh").read_text(encoding="utf-8")
    found = re.search(r'^"\$PYTHON_BIN" -m (\S+) &$', script, re.MULTILINE)
    assert found
    log = tmp_path / "panel.log"
    env = dict(
        os.environ, DRY_RUN="true", TELEGRAM_BOT_TOKEN=token, TELEGRAM_BOT_LOG_FILE=str(log),
        DMARKET_DATA_DIR=str(data_dir), TELEGRAM_ADMIN_IDS="1",
    )
    done = subprocess.run(
        [sys.executable, "-B", "-m", found[1]], cwd=ROOT, env=env, capture_output=True, timeout=60
    )
    return done.returncode, log.read_text(encoding="utf-8") if log.exists() else ""


def test_database_error_is_in_the_log(tmp_path: Path) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("not a folder")
    code, log = _start(tmp_path, blocker / "data")
    assert code == 1
    assert "The panel did not start" in log
    assert "NotADirectoryError" in log


def test_missing_token_is_in_the_log(tmp_path: Path) -> None:
    data = tmp_path / "data"
    data.mkdir()
    _, log = _start(tmp_path, data)
    assert "TELEGRAM_BOT_TOKEN not set in .env!" in log


def test_malformed_token_is_in_the_log(tmp_path: Path) -> None:
    data = tmp_path / "data"
    data.mkdir()
    code, log = _start(tmp_path, data, token="not-a-token")
    assert code == 1
    assert "TokenValidationError" in log
    assert "not-a-token" not in log
