"""Alerts and reports reach Telegram once, whole and with markup it accepts."""

from __future__ import annotations

import asyncio
import os
import re
import signal
import subprocess
import sys
import time
from html.parser import HTMLParser
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.core import daily_briefing
from src.risk.error_reporter import ErrorReporter
from src.risk.pump_detector import PumpDetector
from src.telegram_reporter import TelegramReporter
from src.utils.telegram_html import clip_html, html_to_plain
from tests.unit.test_telegram_notifier_queue import _drain, _notifier, _Session

ROOT = Path(__file__).resolve().parents[2]
NASTY = "limit <5% & 'x' > y"


class _Strict(HTMLParser):
    """Telegram: known tags only, all closed; every other <, > and & is escaped."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=False)
        self.opened: list[str] = []

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        assert tag in {"b", "i", "code", "pre"}, tag
        self.opened.append(tag)

    def handle_endtag(self, tag: str) -> None:
        assert self.opened.pop() == tag

    def handle_data(self, data: str) -> None:
        assert not re.search("[<>&]", data), data


def assert_valid(text: str) -> None:
    parser = _Strict()
    parser.feed(text)
    parser.close()
    assert parser.opened == []


@pytest.mark.parametrize("limit", range(20, 90))
def test_clipped_html_stays_valid(limit: int) -> None:
    text = "<b>HEAD</b>\n<code>a &amp; b &lt;c&gt; " + "tail " * 20 + "</code>"
    clipped = clip_html(text, limit)
    assert len(clipped) <= limit
    assert_valid(clipped)


def test_clipping_keeps_short_text_and_plain_text_is_readable() -> None:
    assert clip_html("<b>x</b>", 8) == "<b>x</b>"
    assert html_to_plain("<b>a</b> &lt; <code>b</code>") == "a < b"


async def test_long_error_is_cut_but_valid() -> None:
    session = _Session()
    await _notifier(session).error("<&>" * 2000)
    assert len(session.texts[0]) <= 4000
    assert_valid(session.texts[0])


async def test_refused_markup_is_sent_as_plain_text() -> None:
    session = _Session((400, {"ok": False, "description": "Bad Request: can't parse entities: ..."}))
    assert await _notifier(session).custom("<b>PnL</b> <5%") is True
    assert session.texts[1].startswith("PnL")


def test_crash_report_is_valid_html() -> None:
    try:
        raise RuntimeError(f"bad {NASTY} " + "<module>" * 40)
    except RuntimeError as e:
        text = ErrorReporter(e, context={"process": NASTY, "long": "<" * 4000}).format_telegram()
    assert len(text) <= 3500
    assert_valid(text)


async def test_crash_report_survives_a_missing_aiohttp(monkeypatch, caplog) -> None:
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456789:not-a-real-token")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "1")
    monkeypatch.setitem(sys.modules, "aiohttp", None)  # `import aiohttp` raises ImportError
    with caplog.at_level("DEBUG", logger="ErrorReporter"):
        await ErrorReporter(RuntimeError("boom"), tb="").send_telegram()
    assert "send failed to https://api.telegram.org/bot<REDACTED>/sendMessage: ModuleNotFoundError" in caplog.text
    assert "not-a-real-token" not in caplog.text


async def test_pump_alerts_escape_the_title() -> None:
    now = time.time()
    db = MagicMock(get_recent_prices=MagicMock(return_value=[(3.0, now - 60), (3.0, now - 600), (2.0, now - 3700)]))
    notifier = MagicMock(custom=AsyncMock())
    detector = PumpDetector(price_db=db, notifier=notifier)
    assert detector.check_price("Sticker | <3 & Love", 3.0) is not None
    await asyncio.sleep(0)
    notifier.custom.assert_called_once()
    assert_valid(notifier.custom.call_args.kwargs["text"])


async def test_briefing_escapes_risk_events(monkeypatch) -> None:
    event = {"severity": "high", "type": "halt", "details": NASTY}
    cursor = MagicMock(fetchone=MagicMock(return_value={"c": 0}))
    db = SimpleNamespace(
        run_in_thread=AsyncMock(side_effect=lambda f, *a, **kw: f(*a, **kw)),
        state_conn=SimpleNamespace(execute=lambda *_: cursor),
        get_equity_snapshots=lambda days: [],
        get_risk_events_today=lambda days_ago: [event],
        record_equity_snapshot=lambda **_: None,
        get_total_equity=lambda b: {"cash": b, "assets": 0.0, "total": b, "count": 0},
    )
    monkeypatch.setattr(daily_briefing, "price_db", db)
    session = _Session()
    monkeypatch.setattr(daily_briefing, "_get_notifier", lambda: _notifier(session))
    risk = MagicMock(pump_detector=None, buy_halt=lambda: None)
    risk.get_state.return_value = SimpleNamespace(
        daily_realized_pnl=0.0, daily_loss_usd=0.0, daily_trade_count=0, daily_trade_limit=1,
        blocked_count_today=0, current_drawdown_pct=0.0, max_drawdown_pct=0.0,
        soft_halt_active=False, daily_halt_active=False,
    )
    assert await daily_briefing.DailyBriefingScheduler(risk, AsyncMock(return_value=43.0))._send_briefing()
    assert_valid(session.texts[0])


class _Db:
    def __init__(self) -> None:
        self.state: dict[str, str] = {}

    def get_state(self, key: str) -> str | None:
        return self.state.get(key)

    def save_state(self, key: str, value: str) -> None:
        self.state[key] = value


async def test_queued_reports_are_not_sent_again() -> None:
    session = _Session()
    notifier = _notifier(session, window=0.05)
    reporter = TelegramReporter(notifier, _Db())
    for _ in range(5):
        await reporter.check_and_send_reports()
    await _drain(notifier)
    text = "\n".join(session.texts)
    for title in ("ЧАСОВОЙ СТАТУС", "ОТЧЁТ КАЖДЫЕ 5 Ч", "СУТОЧНЫЙ ОТЧЁТ", "НЕДЕЛЬНЫЙ ОТЧЁТ"):
        assert text.count(title) == 1


async def test_weekly_numbers_survive_a_restart_and_a_failed_send() -> None:
    db = _Db()
    first = TelegramReporter(SimpleNamespace(accept=AsyncMock(return_value=True)), db)
    first._boot_time = time.time() - 10
    for _ in range(100):
        first.record_cycle(balance=40.0)
    assert "(+" not in (await first._report_weekly()).split("Баланс")[1]  # nothing to compare with
    await first.check_and_send_reports()

    failing = SimpleNamespace(accept=AsyncMock(return_value=False))
    second = TelegramReporter(failing, db, intervals={"weekly": 0})
    second.record_cycle(balance=43.0)
    for _ in range(2):  # a failed send must not move the point of comparison
        await second.check_and_send_reports()
        text = failing.accept.await_args.args[0]
        assert "Циклов всего: 1 (+1 за неделю)" in text
        assert "Баланс: $43.00 (+3.00)" in text


@pytest.mark.skipif(sys.platform != "linux", reason="signals")
def test_kill_by_the_pid_file_stops_the_bot(tmp_path: Path) -> None:
    for name in ("scripts", "src/telegram"):
        (tmp_path / name).mkdir(parents=True)
    (tmp_path / "pyproject.toml").touch()
    script = tmp_path / "scripts/start_telegram_bot.sh"
    script.write_bytes((ROOT / "scripts/start_telegram_bot.sh").read_bytes())
    # test values, only the current name of the admin list
    (tmp_path / ".env").write_text(
        "TELEGRAM_BOT_TOKEN=t\nTELEGRAM_ADMIN_IDS=1\nDMARKET_PUBLIC_KEY=p\nDMARKET_SECRET_KEY=s\n"
    )
    python = tmp_path / "python"
    python.write_text(
        f'#!/bin/bash\ncase "$1" in -m) exec {sys.executable} -c "import time; time.sleep(30)";; '
        f'*) exec {sys.executable} "$@";; esac\n'
    )
    python.chmod(0o755)
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "DMARKET_PYTHON": str(python), "DRY_RUN": "true"}
    process = subprocess.Popen(
        ["bash", str(script)], env=env, cwd=tmp_path, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, start_new_session=True,
    )
    try:
        pid_file = tmp_path / ".run/telegram_bot.pid"
        deadline = time.time() + 10
        while not (pid_file.exists() and pid_file.read_text().strip()) and time.time() < deadline:
            time.sleep(0.05)
        assert pid_file.exists(), process.communicate(timeout=5)[0]
        time.sleep(0.2)
        os.kill(int(pid_file.read_text()), signal.SIGTERM)
        assert process.wait(timeout=5) == 143
        assert not pid_file.exists()
    finally:
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGKILL)
