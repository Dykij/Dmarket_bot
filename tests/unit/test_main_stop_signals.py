"""`python -m src` stops on Ctrl+C and SIGTERM and keeps bot.lock until it has stopped."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

# The real main() and the real loop; only the market cycle, the balance and .env are replaced.
CHILD = """
import sys
from pathlib import Path
import dotenv
dotenv.load_dotenv = lambda *a, **k: False
import src.__main__ as entry
entry.PROJECT_ROOT = Path.cwd()
from src.api.dmarket_api_client import DMarketAPIClient
from src.core.live_shadow import live_shadow
from src.core.target_sniping.core import SnipingLoop

async def balance(self):
    return 10.0

async def cycle(self, game_id):
    print("CYCLE", flush=True)

def stopped():
    print("LOCK", Path("bot.lock").exists(), flush=True)

DMarketAPIClient.get_real_balance = balance
SnipingLoop.run_cycle = cycle
live_shadow.stop = stopped  # the last step of the shutdown
entry.main()
print("END", flush=True)
"""


@pytest.mark.parametrize("sig", [signal.SIGINT, signal.SIGTERM])
def test_a_signal_stops_the_bot_and_the_lock_goes_last(tmp_path: Path, sig: signal.Signals) -> None:
    env = {
        **os.environ,
        "PYTHONPATH": str(ROOT), "PYTHONDONTWRITEBYTECODE": "1", "DMARKET_DATA_DIR": str(tmp_path / "data"),
        "DRY_RUN": "true", "LOG_TO_FILE": "false", "HEALTH_PORT": "",
        "WATCHDOG_HEARTBEAT_FILE": str(tmp_path / "beat"), "WATCHDOG_STATE_FILE": str(tmp_path / "state"),
        "DMARKET_PUBLIC_KEY": "ab" * 32, "DMARKET_SECRET_KEY": "cd" * 32,
        "TELEGRAM_BOT_TOKEN": "", "TELEGRAM_CHAT_ID": "",
    }
    bot = subprocess.Popen(
        [sys.executable, "-c", CHILD], cwd=tmp_path, env=env, text=True,
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
    )
    try:
        assert bot.stdout is not None
        assert bot.stdout.readline() == "CYCLE\n"  # now the loop sleeps until the next cycle
        assert (tmp_path / "bot.lock").exists()
        bot.send_signal(sig)
        out, _ = bot.communicate(timeout=20)
    finally:
        bot.kill()
        bot.wait()
    assert out == "LOCK True\nEND\n"  # no second cycle, the lock is still there during the shutdown
    assert bot.returncode == 0
    assert not (tmp_path / "bot.lock").exists()
