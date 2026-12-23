"""The owner sees halted buys: health page, /status, two messages, the briefing."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.config import Config
from src.core import daily_briefing
from src.core.target_sniping.scheduler import _SchedulerMixin
from src.db.price_history import price_db
from src.risk.liquidity_manager import LiquidityManager
from src.risk.risk_manager import DaySummary, RiskManager
from src.telegram.control_bot.formatters import format_status
from src.telegram.control_bot.state import BotState
from src.telegram.notifier import notifier
from src.utils import health_server
from src.utils.health_server import HealthState


@pytest.fixture
def store(monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    state: dict[str, str] = {}
    monkeypatch.setattr(price_db, "get_state", state.get)
    monkeypatch.setattr(price_db, "save_state", state.__setitem__)
    monkeypatch.setattr(price_db, "get_total_equity", lambda cash: {"count": 0, "assets": 0.0, "frozen": 0.0})
    monkeypatch.setattr(Config, "DRY_RUN", False)  # nothing here trades; DRY_RUN has a stop of its own
    return state


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    accept = AsyncMock(return_value=True)
    monkeypatch.setattr(notifier, "accept", accept)
    return accept


@pytest.fixture
def health(monkeypatch: pytest.MonkeyPatch) -> HealthState:
    fresh = HealthState()
    monkeypatch.setattr(health_server, "health_state", fresh)
    return fresh


def _loop(risk: RiskManager) -> _SchedulerMixin:
    loop = _SchedulerMixin()
    loop.risk = risk
    loop.liquidity = LiquidityManager()
    loop.pump_detector = MagicMock(stats=lambda: {"active_blacklist_size": 2, "total_detections": 7})
    loop.client = MagicMock(circuit_breaker_status=lambda: {"market": {"state": "closed"}})
    return loop


def _risk() -> RiskManager:
    return RiskManager(
        daily_loss_limit_usd=10.0, daily_trade_limit=200, soft_halt_drawdown_pct=5.0, initial_equity_usd=100.0
    )


async def test_health_page_gets_the_real_numbers(store, sent, health) -> None:
    risk = _risk()
    risk._update_equity(97.0)
    risk.record_trade_outcome(pnl_usd=-3.0, trade_type="sell")
    await _loop(risk)._publish_risk()
    snap = health.snapshot()
    assert snap["process"]["cycle_count"] == 1
    assert snap["equity"] == {"current_usd": 97.0, "peak_usd": 100.0, "drawdown_pct": 3.0}
    assert snap["daily"] == {"pnl_usd": -3.0, "trade_count": 1}
    assert snap["pump_detector"] == {"active_blacklist_size": 2, "total_detections": 7}
    assert snap["circuit_breakers"]["dmarket"] == {"market": {"state": "closed"}}
    assert snap["halts"]["buys_halted"] is False
    assert health.is_ready() is True


@pytest.mark.parametrize("act", [
    lambda r: r._update_equity(94.0),
    lambda r: r.record_trade_outcome(pnl_usd=-10.0, trade_type="sell"),
    lambda r: [r.record_trade_outcome(pnl_usd=-1.0, trade_type="sell") for _ in range(3)],
])
async def test_not_ready_while_buys_are_halted(store, sent, health, act) -> None:
    risk = _risk()
    act(risk)
    await _loop(risk)._publish_risk()
    assert health.is_ready() is False
    assert health.snapshot()["halts"]["buys_halted"] is True
    assert health.snapshot()["halts"]["reason"]


async def test_one_message_at_the_start_and_one_at_the_end(store, sent, health) -> None:
    risk = _risk()
    loop = _loop(risk)
    await loop._publish_risk()
    sent.assert_not_awaited()

    for equity in (94.0, 93.0, 80.0):  # the reason changes too: one message all the same
        risk._update_equity(equity)
        await loop._publish_risk()
    assert sent.await_count == 1
    assert "Покупки остановлены" in sent.await_args.args[0]
    assert "просадка 6.0%" in sent.await_args.args[0]

    await _loop(risk)._publish_risk()  # restart during the halt
    assert sent.await_count == 1

    risk._update_equity(100.0)
    restarted = _loop(risk)
    await restarted._publish_risk()
    await restarted._publish_risk()
    assert sent.await_count == 2
    assert "Остановка покупок снята" in sent.await_args.args[0]
    assert "просадка 6.0%" in sent.await_args.args[0]


async def test_undelivered_message_is_sent_again(store, sent, health) -> None:
    risk = _risk()
    risk._update_equity(94.0)
    loop = _loop(risk)
    sent.return_value = False
    await loop._publish_risk()
    assert not store.get("announced_buy_halt")
    sent.return_value = True
    await loop._publish_risk()
    await loop._publish_risk()
    assert sent.await_count == 2


async def test_broken_notifier_does_not_stop_the_loop(store, sent, health, caplog) -> None:
    risk = _risk()
    risk._update_equity(94.0)
    sent.side_effect = RuntimeError("boom")
    await _loop(risk)._publish_risk()
    assert "risk state not published: RuntimeError: boom" in caplog.text
    assert health.is_ready() is False


async def test_status_has_the_reason_only_while_running(store) -> None:
    risk = _risk()
    risk._update_equity(94.0)
    bot = BotState()
    assert (await bot.status())["buy_halt"] is None
    bot.is_running = True
    bot.sniping_loop = _loop(risk)  # type: ignore[assignment]  # only buy_halt() is called
    reason = (await bot.status())["buy_halt"]
    assert "просадка 6.0%" in reason
    assert f"⛔ *Покупки остановлены:* {reason}\n" in format_status(True, buy_halt=reason)
    assert "Покупки остановлены" not in format_status(True)


def _spend(usd: float) -> Callable[[_SchedulerMixin, pytest.MonkeyPatch], None]:
    return lambda loop, mp: loop.liquidity.record_spend(usd)


def _hold(count: int, usd: float, frozen: float = 0.0) -> Callable[[_SchedulerMixin, pytest.MonkeyPatch], None]:
    held = {"count": count, "assets": usd, "frozen": frozen}
    return lambda loop, mp: mp.setattr(price_db, "get_total_equity", lambda cash: held)


@pytest.mark.parametrize(
    ("cash", "act", "kind"),
    [
        (43.0, _spend(5.90), None),  # 15% of 43 is 6.45, the cheapest item costs 0.50
        (43.0, _spend(6.00), "daily_spend"),
        (5.40, _spend(0.0), "low_cash"),  # 0.40 above the reserve
        (43.0, _hold(0, 0.0, frozen=37.4), None),
        (43.0, _hold(0, 0.0, frozen=37.6), "low_cash"),  # sale money on hold leaves 0.40
        (43.0, _hold(29, 99.4), None),
        (43.0, _hold(30, 40.0), "inventory_cap"),
        (43.0, _hold(5, 99.6), "inventory_cap"),
    ],
)
async def test_used_up_limits_are_shown_without_a_message(store, sent, health, monkeypatch, cash, act, kind) -> None:
    for name, value in {
        "MIN_PRICE_USD": 0.50, "BALANCE_RESERVE_USD": 5.0,
        "MAX_TOTAL_INVENTORY_ITEMS": 30, "MAX_TOTAL_INVENTORY_VALUE": 100.0,
    }.items():
        monkeypatch.setattr(Config, name, value)
    loop = _loop(_risk())
    loop._last_balance = cash
    act(loop, monkeypatch)
    await loop._publish_risk()
    halt = await loop.buy_halt()
    assert (halt.kind if halt else None) == kind
    assert health.is_ready() is (kind is None)
    if kind != "low_cash":  # the answer is the gate's own one
        assert loop.liquidity.can_spend(0.50, "a8db", cash) is (kind != "daily_spend")
    sent.assert_not_awaited()


async def test_simulation_stops_at_a_smaller_drawdown(store, sent, health, monkeypatch) -> None:
    risk = _risk()
    risk._update_equity(98.0)
    loop = _loop(risk)
    assert await loop.buy_halt() is None
    monkeypatch.setattr(Config, "DRY_RUN", True)
    halt = await loop.buy_halt()
    assert halt is not None
    assert halt.full_text == "просадка 2.0% при пороге симуляции 1.5%"
    await loop._publish_risk()
    sent.assert_awaited_once()


async def test_main_loop_publishes_after_a_cycle(store, sent, health, monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("WATCHDOG_HEARTBEAT_FILE", str(tmp_path / "beat"))
    risk = _risk()
    risk._update_equity(94.0)
    loop = _loop(risk)
    loop.target_games, loop.empty_page_count = ["a8db"], 0
    loop.client = MagicMock(circuit_breaker_status=dict, rate_limiter_status=dict, close=AsyncMock())
    loop.self_reflection = MagicMock(maybe_run_reflection=AsyncMock())
    monkeypatch.setattr(loop, "run_cycle", AsyncMock())
    task = asyncio.create_task(loop.start())
    try:
        async with asyncio.timeout(5):
            while not sent.await_count:
                await asyncio.sleep(0.01)
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
    assert health.snapshot()["equity"]["current_usd"] == 94.0
    assert loop.briefing_scheduler is not None
    assert loop.briefing_scheduler._get_halt == loop.buy_halt


async def test_locked_db_does_not_hide_the_status(store, sent, health, monkeypatch, caplog) -> None:
    monkeypatch.setattr(price_db, "get_total_equity", MagicMock(side_effect=OSError("database is locked")))
    bot = BotState()
    bot.is_running = True
    bot.sniping_loop = _loop(_risk())  # type: ignore[assignment]  # only buy_halt() is called
    status = await bot.status()
    assert status["is_running"] is True
    assert status["buy_halt"] is None
    assert "buy limits unknown: OSError: database is locked" in caplog.text
    await _loop(_risk())._publish_risk()
    assert health.snapshot()["process"]["cycle_count"] == 1


async def _briefing(monkeypatch: pytest.MonkeyPatch, risk: RiskManager, note: str) -> tuple[str, MagicMock]:
    db = MagicMock()
    db.run_in_thread = AsyncMock(side_effect=lambda f, *a, **kw: f(*a, **kw))
    db.state_conn.execute.return_value.fetchone.return_value = {"c": 4}
    today = datetime.now(timezone.utc)
    db.get_equity_snapshots.return_value = [
        {"date": (today - timedelta(days=n)).strftime("%Y-%m-%d"), "total": total} for n, total in ((2, 50.0), (1, 80.0))
    ]
    db.get_risk_events_today.return_value = []
    db.get_total_equity.return_value = {"cash": 94.0, "assets": 0.0, "total": 94.0, "count": 0}
    monkeypatch.setattr(daily_briefing, "price_db", db)
    accept = AsyncMock(return_value=True)
    monkeypatch.setattr(daily_briefing, "_get_notifier", lambda: SimpleNamespace(accept=accept))
    scheduler = daily_briefing.DailyBriefingScheduler(risk, AsyncMock(return_value=94.0))
    assert await scheduler._send_briefing(note=note)
    return accept.await_args.args[0], db


async def test_midnight_briefing_reports_the_finished_day(store, monkeypatch) -> None:
    risk = _risk()
    yesterday = (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y-%m-%d")
    risk.previous_day = DaySummary(yesterday, -12.5, 9, 31, ("убыток за день <b>",))
    risk._update_equity(94.0)
    text, db = await _briefing(monkeypatch, risk, "scheduled")
    assert f"— {yesterday} UTC" in text
    assert "$-12.50" in text
    assert "9/200 (blocked: 31)" in text
    assert "За день покупки останавливались:</b> убыток за день &lt;b&gt;" in text
    assert "Сейчас покупки остановлены:</b> просадка 6.0%" in text
    assert "size halved" not in text
    assert "(+17.50% vs yesterday)" in text  # 94 against 80, not against 50 two days ago
    start, end = db.state_conn.execute.call_args.args[1]
    midnight = daily_briefing.DailyBriefingScheduler._today_start_ts()
    assert (start, end) == (midnight - 86400, midnight)
    db.get_risk_events_today.assert_called_once_with(days_ago=1)
    # The equity row is written under the new date, so yesterday's profit does not go there
    assert db.record_equity_snapshot.call_args.kwargs["realized_pnl"] == 0.0


@pytest.mark.parametrize(("note", "date"), [("startup", None), ("scheduled", "2020-01-01")])
async def test_other_briefings_report_the_current_day(store, monkeypatch, note, date) -> None:
    risk = _risk()
    day = date or (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y-%m-%d")
    risk.previous_day = DaySummary(day, -12.5, 9, 31, ("x",))
    risk.record_trade_outcome(pnl_usd=2.0, trade_type="sell")
    text, db = await _briefing(monkeypatch, risk, note)
    assert "$+2.00" in text
    assert "За день" not in text
    db.get_risk_events_today.assert_called_once_with(days_ago=0)
