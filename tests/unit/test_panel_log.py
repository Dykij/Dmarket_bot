"""The log of the Telegram panel: no key in the text of an error, and its settings are its own (fake keys)."""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
import structlog

from src.utils.logging_setup import configure_logging

ROOT = Path(__file__).parents[2]
KEY = "ab" * 32
SIGNATURE = "cd" * 64


@pytest.fixture
def panel_logging() -> Iterator[None]:
    """Give back the root logger and the structlog settings that configure_logging replaces."""
    root, before = logging.getLogger(), structlog.get_config()
    was_configured, handlers, level = structlog.is_configured(), root.handlers, root.level
    root.handlers = []
    yield
    root.handlers = handlers
    root.setLevel(level)
    structlog.reset_defaults()
    if was_configured:
        structlog.configure(**before)


def _signed_request(text: str) -> None:
    raise RuntimeError(text)


def _log_failure(how: str, text: str) -> None:
    log = structlog.get_logger("panel-test")
    try:
        _signed_request(text)
    except RuntimeError as e:
        if how == "traceback":
            log.error("request failed", exc_info=True)
        elif how == "text and traceback":  # as get_aggregated_prices does
            log.warning(f"request failed: {e}", exc_info=True)
        elif how == "exception()":
            log.exception("request failed")
        else:
            log.error("request failed", exc_info=e, headers={"X-Api-Key": KEY})


@pytest.mark.parametrize("json_format", [False, True], ids=["plain", "json"])
@pytest.mark.parametrize("how", ["traceback", "text and traceback", "exception()", "error and field"])
def test_no_key_in_the_text_of_an_error(
    panel_logging: None, capsys: pytest.CaptureFixture[str], how: str, json_format: bool
) -> None:
    configure_logging(component="control_bot", json_format=json_format)

    _log_failure(how, f"X-Api-Key: {KEY} X-Request-Sign: dmar ed25519 {SIGNATURE}")

    out, err = capsys.readouterr()  # logging itself reports its own failures to stderr too
    assert [part for part in (KEY, SIGNATURE) if part[:12] in out + err] == []
    assert "Logging error" not in err
    traceback = json.loads(err.splitlines()[-1])["exception"] if json_format else err
    assert "Traceback (most recent call last)" in traceback
    assert "in _signed_request" in traceback
    assert "RuntimeError: [REDACTED_BY_SECURITY_AUDITOR]" in traceback
    assert "request failed" in err


@pytest.mark.parametrize("json_format", [False, True], ids=["plain", "json"])
def test_error_without_a_key_is_shown_as_it_is(
    panel_logging: None, capsys: pytest.CaptureFixture[str], json_format: bool
) -> None:
    configure_logging(component="control_bot", json_format=json_format)

    _log_failure("traceback", "HTTP 502 for offer 12345")

    err = capsys.readouterr().err
    assert "RuntimeError: HTTP 502 for offer 12345" in err
    assert "REDACTED" not in err


def test_field_that_cannot_be_shown_does_not_break_the_caller(
    panel_logging: None, capsys: pytest.CaptureFixture[str]
) -> None:
    class Broken:
        def __repr__(self) -> str:
            raise ValueError("no text")

    configure_logging(component="control_bot")
    structlog.get_logger("panel-test").warning("offer skipped", offer=Broken())

    err = capsys.readouterr().err
    assert "offer skipped" in err
    assert "offer=[REDACTED - scrub error]" in err.replace("'", "")


PANEL = """
import asyncio, json, logging, sys

import structlog

import src.telegram.__main__ as panel

CLIENT = "src.api.dmarket_api_client"
configure = panel.configure_logging
seen = []


def state():
    root = logging.getLogger()
    settings = structlog.get_config()
    settings["processors"] = list(settings["processors"])  # copies: the lists could be changed in place
    return structlog.is_configured(), settings, root.level, [(h, h.formatter, list(h.filters)) for h in root.handlers]


def spy(**kwargs):
    configure(**kwargs)
    seen.append((CLIENT in sys.modules, state()))


def run(coroutine):  # the panel is about to start: everything is imported
    coroutine.close()
    seen.append((CLIENT in sys.modules, state()))


panel.configure_logging, asyncio.run = spy, run
code = panel.run()
(before, own), (after, now) = seen
print(json.dumps({"code": code, "client": [before, after], "configured": own[0], "same": own == now}))
"""


def test_importing_the_client_keeps_the_logging_of_the_panel(tmp_path: Path) -> None:
    """In its own process: here the client is imported already."""
    env = dict(
        os.environ, DMARKET_DATA_DIR=str(tmp_path), DRY_RUN="true",
        TELEGRAM_BOT_TOKEN="1:fake", TELEGRAM_ADMIN_ID="1",  # noqa: S106
    )
    env.pop("TELEGRAM_BOT_LOG_FILE", None)
    done = subprocess.run(
        [sys.executable, "-B", "-c", PANEL], cwd=ROOT, env=env, capture_output=True, text=True, timeout=60
    )
    assert done.returncode == 0, done.stderr[-2000:]
    assert json.loads(done.stdout.splitlines()[-1]) == {
        "code": 0, "client": [False, True], "configured": True, "same": True
    }
