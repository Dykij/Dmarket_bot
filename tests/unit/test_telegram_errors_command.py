"""/errors: последние ошибки процесса в панели, токен не показывается."""

from __future__ import annotations

import logging

from src.telegram.control_bot import error_log
from tests.unit.test_telegram_handlers import chat  # noqa: F401  (fixture)

FAKE_TOKEN = "123456789:" + "ab" * 32  # форма токена, не настоящий


def test_redact_hides_token_shape() -> None:
    text = error_log.redact(f"GET https://api.telegram.org/bot{FAKE_TOKEN}/getMe failed")
    assert FAKE_TOKEN not in text
    assert "<токен скрыт>" in text


def test_buffer_keeps_last_errors_and_skips_warnings(monkeypatch) -> None:
    handler = error_log.RecentErrorsHandler(capacity=3)
    log = logging.getLogger("test.errors.buffer")
    log.addHandler(handler)
    try:
        log.warning("only a warning")
        for i in range(4):
            log.error("boom %s", i)
    finally:
        log.removeHandler(handler)
    texts = [r.text for r in handler.recent()]
    assert texts == ["boom 3", "boom 2", "boom 1"]  # новые сверху, старые вытеснены


async def test_errors_command_empty_then_filled(chat, monkeypatch) -> None:  # noqa: F811
    handler = error_log.RecentErrorsHandler()
    monkeypatch.setattr(error_log, "_handler", handler)

    empty = (await chat.say("/errors"))[-1]
    assert "Ошибок с последнего запуска нет" in empty

    log = logging.getLogger("test.errors.command")
    log.addHandler(handler)
    try:
        log.error(f"poll failed: bot{FAKE_TOKEN}")
    finally:
        log.removeHandler(handler)

    shown = (await chat.say("/errors"))[-1]
    assert "poll failed" in shown
    assert FAKE_TOKEN not in shown
