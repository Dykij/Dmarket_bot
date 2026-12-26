"""No key and no request signature reaches the log of the bot (fake keys, no network).

The bot starts in its own process: the logging of `src.__main__` is set up when the module is imported,
and rich, which prints the local variables of a traceback, is installed here as it is on the owner's machine.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import aiohttp
import pytest
from multidict import CIMultiDict, CIMultiDictProxy
from tenacity import wait_none
from yarl import URL

from src.api.dmarket_api_client import DMarketAPIClient
from src.api.dmarket_api_client import account as account_module
from src.api.dmarket_api_client.exceptions import DMarketResponseError
from src.config import Config

ROOT = Path(__file__).parents[2]
PUBLIC = "1f2e3d4c5b6a7988" * 4
SECRET = "9a8b7c6d5e4f3021" * 4
NOT_HEX = "zq7wzx5vzt3rzp1n" * 4  # a damaged secret key: signing with it fails

CHILD = """
import asyncio, json, os, sys
from pathlib import Path
from unittest.mock import AsyncMock

import rich  # without it structlog would not print local variables and the test would prove nothing
from cryptography.fernet import Fernet
from tenacity import wait_none

import src.__main__ as bot

work, public, secret, not_hex = Path(sys.argv[1]), *sys.argv[2:5]
bot.LOG_TO_FILE, bot.LOG_FILE = True, work / "bot.log"
bot._configure_logging()

from src.api.dmarket_api_client import DMarketAPIClient
from src.config import Config
from src.utils.clock_sync import clock_sync
from src.utils.vault import vault

clock_sync.ensure_synced = AsyncMock()
signatures = []


class Session:
    def request(self, *args, headers, **kwargs):
        signatures.append(headers["X-Request-Sign"].split()[-1])
        raise RuntimeError("connection lost")


def client(key):
    made = DMarketAPIClient(public, key)
    made.RETRY_WAIT = wait_none()
    made.get_session = AsyncMock(return_value=Session())
    return made


async def main():
    for key in (secret, not_hex):  # the request fails; the signing fails
        await client(key).get_user_inventory_detailed("a8db")
        await client(key).get_aggregated_prices("a8db", titles=["X"])
    vault._fernet = Fernet(Fernet.generate_key())
    Config.DRY_RUN = False
    client(not_hex)  # the key is refused at the start


asyncio.run(main())
(work / "signatures.json").write_text(json.dumps(signatures))
"""


@pytest.mark.parametrize("level", ["DEBUG", "INFO", "WARNING", "ERROR"])
def test_no_key_and_no_signature_in_the_log(tmp_path: Path, level: str) -> None:
    env = dict(
        os.environ, DMARKET_DATA_DIR=str(tmp_path), LOG_LEVEL=level, LOG_TO_FILE="false", DRY_RUN="true", COLUMNS="200"
    )
    done = subprocess.run(
        [sys.executable, "-B", "-c", CHILD, str(tmp_path), PUBLIC, SECRET, NOT_HEX],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=60,
    )
    assert done.returncode == 0, done.stderr[-2000:]
    signatures = json.loads((tmp_path / "signatures.json").read_text())
    assert len(signatures) == 2

    for name, log in {
        "stdout": done.stdout, "stderr": done.stderr, "file": (tmp_path / "bot.log").read_text(encoding="utf-8")
    }.items():
        plain = re.sub(r"\x1b\[[0-9;]*m", "", log)
        found = [value[:4] for value in (PUBLIC, SECRET, NOT_HEX, *signatures) if value[:12] in plain]
        assert found == [], name
        if name != "stdout":  # the errors themselves are still there, with a traceback
            assert "Failed to initialize Ed25519 key" in plain
            assert "Traceback (most recent call last)" in plain
            assert ("Detailed inventory fetch failed" in plain) is (level != "ERROR")


BODY = "body-of-the-answer"


class _Refused:
    """An HTTP answer with an error status and the headers of the signed request."""

    def __init__(self, status: int) -> None:
        self.status = status
        self.headers = {"X-Answer": BODY}
        self.history = ()
        signed = CIMultiDictProxy(CIMultiDict({"X-Request-Sign": "ab" * 64}))
        self.request_info = aiohttp.RequestInfo(URL("https://example.invalid"), "GET", signed)

    async def __aenter__(self) -> _Refused:
        return self

    async def __aexit__(self, *args: object) -> None:
        return None

    async def text(self) -> str:
        return BODY


@pytest.fixture
def refusing_client(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr("src.utils.clock_sync.clock_sync.ensure_synced", AsyncMock())
    monkeypatch.setattr(Config, "DRY_RUN", True)
    monkeypatch.setattr(DMarketAPIClient, "RETRY_WAIT", wait_none())
    log = MagicMock()
    monkeypatch.setattr(account_module, "logger", log)

    def make(status: int) -> tuple[DMarketAPIClient, MagicMock]:
        client = DMarketAPIClient(PUBLIC, SECRET)
        session = SimpleNamespace(request=lambda *args, **kwargs: _Refused(status))
        client.get_session = AsyncMock(return_value=session)  # type: ignore[method-assign]
        return client, log

    return make


@pytest.mark.parametrize("status", [404, 500])  # 500 is retried and arrives as a RetryError
async def test_inventory_failure_shows_type_and_status_only(refusing_client, status: int) -> None:
    client, log = refusing_client(status)

    assert await client.get_user_inventory_detailed("a8db") is None

    log.warning.assert_called_once_with(f"Detailed inventory fetch failed: DMarketResponseError, HTTP {status}")


@pytest.mark.parametrize("cached", [True, False])
@pytest.mark.parametrize(
    ("error", "level", "brief"),
    [
        (DMarketResponseError(MagicMock(), (), status=502, message=BODY), "warning", "DMarketResponseError, HTTP 502"),
        (aiohttp.ServerDisconnectedError(BODY), "warning", "ServerDisconnectedError"),
        (ValueError(BODY), "error", "ValueError"),
    ],
)
async def test_balance_failure_shows_type_and_status_only(
    refusing_client, monkeypatch: pytest.MonkeyPatch, error: Exception, level: str, brief: str, cached: bool
) -> None:
    client, log = refusing_client(500)
    client.make_request = AsyncMock(side_effect=error)
    monkeypatch.setenv("DRY_RUN_BALANCE_FALLBACK", "50")
    monkeypatch.setattr(DMarketAPIClient, "_cached_balance", 40.0 if cached else None)
    monkeypatch.setattr(DMarketAPIClient, "_cached_balance_ts", account_module.clock.monotonic_ts())

    assert await client.get_real_balance() == (40.0 if cached else 50.0)

    (call,) = getattr(log, level).call_args_list
    assert call.args[0].endswith(f": {brief}")
    assert BODY not in str(call)
