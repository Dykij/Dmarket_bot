"""/errors: последние ошибки процесса в панели, токен не показывается."""

from __future__ import annotations

import logging

import pytest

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


async def _ten_errors(chat, monkeypatch, *, logger: str, text: str) -> list[str]:  # noqa: F811
    """Answer of /errors after ten errors; error 9 is the newest."""
    handler = error_log.RecentErrorsHandler()
    monkeypatch.setattr(error_log, "_handler", handler)
    for i in range(10):
        handler.emit(logging.LogRecord(logger, logging.ERROR, __file__, 1, f"{i} {text}", None, None))
    return await chat.say("/errors")


async def test_ten_errors_of_markup_characters_all_fit(chat, monkeypatch) -> None:  # noqa: F811
    """Escaping doubles the text, but Telegram counts it after parsing."""
    (shown,) = await _ten_errors(chat, monkeypatch, logger="test_[errors]", text="_*[" * 100)
    assert "(10, новые сверху)" in shown
    assert shown.count("_*[" * 90) == 10


@pytest.mark.parametrize(
    ("logger", "text"), [("test_[errors]", "😀" * 300), ("a_b*" * 50, "_*[" * 100)], ids=["emoji", "long-logger"]
)
async def test_oldest_errors_are_left_out_whole_when_ten_do_not_fit(chat, monkeypatch, logger, text) -> None:  # noqa: F811
    (shown,) = await _ten_errors(chat, monkeypatch, logger=logger, text=text)
    records = [line for line in shown.splitlines() if line.startswith("    ")]
    assert [int(r.split()[0]) for r in records] == list(range(9, 9 - len(records), -1))
    assert 5 <= len(records) < 10
    assert {len(r) for r in records} == {4 + error_log.MAX_TEXT}  # none of them is cut
    assert f"показано {len(records)} из 10" in shown
    assert shown.endswith("в логе на сервере.")
