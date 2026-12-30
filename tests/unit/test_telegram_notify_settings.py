"""Настройки уведомлений: выключатели отчётов, тихие часы, команда /notify."""

from __future__ import annotations

import calendar
from typing import Any
from unittest.mock import AsyncMock

import pytest

from src.telegram import notify_settings as ns
from src.telegram.notifier import _TelegramNotifier
from src.telegram_reporter import TelegramReporter
from tests.unit.test_telegram_handlers import chat  # noqa: F401  (fixture)


def _utc(hour: int) -> float:
    return calendar.timegm((2026, 12, 30, hour, 30, 0, 0, 0, 0))


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("DMARKET_DATA_DIR", str(tmp_path))
    return tmp_path


def test_quiet_hours_across_midnight_and_inside_the_day() -> None:
    night = ns.NotifySettings(quiet_from=23, quiet_to=7, utc_offset=0)
    assert night.is_quiet(_utc(23)) and night.is_quiet(_utc(3))
    assert not night.is_quiet(_utc(7)) and not night.is_quiet(_utc(12))
    day = ns.NotifySettings(quiet_from=9, quiet_to=17, utc_offset=0)
    assert day.is_quiet(_utc(9)) and not day.is_quiet(_utc(17))
    shifted = ns.NotifySettings(quiet_from=23, quiet_to=7, utc_offset=3)  # 02:30 по +3
    assert shifted.is_quiet(_utc(23))
    assert not ns.NotifySettings().is_quiet(_utc(3))  # тихие часы не заданы


def test_save_load_roundtrip_and_damaged_file_gives_defaults(data_dir) -> None:
    s = ns.NotifySettings(quiet_from=23, quiet_to=7, utc_offset=3)
    s.reports["daily"] = False
    ns.save(s)
    back = ns.load()
    assert back.reports["daily"] is False and back.quiet_from == 23 and back.utc_offset == 3
    (data_dir / ns.FILE_NAME).write_text("{not json", encoding="utf-8")
    assert ns.load() == ns.NotifySettings()


async def test_notify_command_saves_and_shows(chat, data_dir) -> None:  # noqa: F811
    shown = (await chat.say("/notify report daily off"))[-1]
    assert "🔕 daily" in shown
    assert ns.load().report_enabled("daily") is False
    (await chat.say("/notify quiet 23 7 +3"))
    s = ns.load()
    assert (s.quiet_from, s.quiet_to, s.utc_offset) == (23, 7, 3)
    bad = (await chat.say("/notify quiet 25 7"))[-1]
    assert "от 0 до 23" in bad
    assert ns.load().quiet_from == 23  # неверный ввод ничего не меняет


class _Session:
    closed = False

    def __init__(self) -> None:
        self.payloads: list[dict[str, Any]] = []

    def post(self, _url: str, json: dict[str, Any]) -> Any:
        self.payloads.append(json)
        return _Ok()

    async def close(self) -> None:
        self.closed = True


class _Ok:
    status = 200

    async def text(self) -> str:
        return "{}"

    async def __aenter__(self) -> _Ok:
        return self

    async def __aexit__(self, *_: object) -> None:
        return None


async def test_info_is_silent_in_quiet_hours_but_warnings_are_not(data_dir, monkeypatch) -> None:
    ns.save(ns.NotifySettings(quiet_from=0, quiet_to=23))  # тихо почти весь день
    session = _Session()
    n = _TelegramNotifier()
    n._token, n._chat_id, n._enabled = "1:t", "1", True
    n._session = session  # type: ignore[assignment]
    await n.custom("отчёт", severity="info")
    await n.custom("авария", severity="warning")
    assert session.payloads[0]["disable_notification"] is True  # info: без звука, но доставлено
    assert session.payloads[1]["disable_notification"] is False


async def test_disabled_report_is_not_sent_and_not_backlogged(data_dir) -> None:
    ns.save(ns.NotifySettings(reports={"hourly": False, "cron": True, "daily": True, "weekly": True}))

    store: dict[str, str] = {}

    class _Db:
        def get_state(self, key: str) -> str | None:
            return store.get(key)

        def save_state(self, key: str, value: str) -> None:
            store[key] = value

    notifier = AsyncMock()
    notifier.accept = AsyncMock(return_value=True)
    reporter = TelegramReporter(notifier, _Db(), get_stats=None)
    reporter._generate_report = AsyncMock(return_value="отчёт")  # type: ignore[method-assign]
    await reporter.check_and_send_reports()
    sent_types = [c.args[0] for c in reporter._generate_report.call_args_list]
    assert "hourly" not in sent_types and "cron" in sent_types
    assert float(store["report_last_sent_hourly"]) > 0  # долг не копится
