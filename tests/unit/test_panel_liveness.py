"""The owner learns that the cycle does not work, that trading stands after a restart, that the server is off."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import aiohttp
import pytest
from tenacity import Future, RetryError

from src.api.dmarket_api_client.backoff import CircuitOpenError
from src.core.target_sniping import core, cycle_watch, scheduler
from src.core.target_sniping.core import SnipingLoop
from src.core.target_sniping.cycle_context import CycleContext
from src.core.target_sniping.cycle_watch import STALE_AFTER_S, ConnectionProblem, CycleWatch
from src.db.price_history import price_db
from src.telegram.control_bot import external_ping, lifecycle
from src.telegram.control_bot.commands import control
from src.telegram.control_bot.formatters import format_status
from src.telegram.control_bot.state import BotState, remember_trading, trading_was_on
from src.telegram.notifier import notifier

pytestmark = pytest.mark.asyncio


@pytest.fixture
def now(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    clock = SimpleNamespace(t=1000.0)
    monkeypatch.setattr(cycle_watch, "time", SimpleNamespace(monotonic=lambda: clock.t))
    return clock


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    accept = AsyncMock(return_value=True)
    monkeypatch.setattr(notifier, "accept", accept)
    return accept


@pytest.fixture
def store(monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    saved: dict[str, str] = {}
    monkeypatch.setattr(price_db, "get_state", saved.get)
    monkeypatch.setattr(price_db, "save_state", saved.__setitem__)
    return saved


def _loop() -> SnipingLoop:
    loop = SnipingLoop.__new__(SnipingLoop)
    loop.cycle_watch = CycleWatch()
    return loop


# --- the cycle ---------------------------------------------------------------------------------

async def test_one_message_when_cycles_fail_and_one_when_they_work(now, sent) -> None:
    loop = _loop()
    for _ in range(3):
        now.t += STALE_AFTER_S / 4
        loop.cycle_watch.begin()
        loop.cycle_watch.end("DMarket <не> отдал цены")
        await loop._tell_about_stale_cycle()
    sent.assert_not_awaited()

    now.t += STALE_AFTER_S / 4
    await loop._tell_about_stale_cycle()
    await loop._tell_about_stale_cycle()
    assert sent.await_count == 1
    assert "Уже 10 мин" in sent.await_args.args[0]
    assert "DMarket &lt;не&gt; отдал цены" in sent.await_args.args[0]

    loop.cycle_watch.end(None)
    await loop._tell_about_stale_cycle()
    await loop._tell_about_stale_cycle()
    assert sent.await_count == 2
    assert "снова работает" in sent.await_args.args[0]


async def test_hung_cycle_is_named(now, sent) -> None:
    loop = _loop()
    loop.cycle_watch.begin()
    loop.cycle_watch.end(None)
    loop.cycle_watch.begin()
    now.t += STALE_AFTER_S
    await loop._tell_about_stale_cycle()
    assert "завис" in sent.await_args.args[0]


async def test_hang_after_a_failed_cycle_is_named(now) -> None:
    watch = CycleWatch()
    watch.begin()
    watch.end("сбой связи")
    assert watch.describe() == "ещё не было: сбой связи"
    watch.begin()
    now.t += STALE_AFTER_S
    assert "завис" in watch.problem


async def test_refused_keys_are_not_called_a_network_failure() -> None:
    """The client stops asking after 5 refusals: the reason must survive the open circuit."""
    def http(status: int) -> aiohttp.ClientResponseError:
        return aiohttp.ClientResponseError(MagicMock(), (), status=status)

    last_attempt = Future(3)
    last_attempt.set_exception(http(503))
    name = ConnectionProblem().name
    assert "HTTP 401" in name(http(401)) and "ключи API" in name(CircuitOpenError("trade", 30.0))
    assert name(RetryError(last_attempt)) == "сбой связи с DMarket (HTTP 503)"
    assert name(CircuitOpenError("trade", 30.0)) == "сбой связи с DMarket (CircuitOpenError)"


async def test_undelivered_message_is_sent_again(now, sent) -> None:
    loop = _loop()
    now.t += STALE_AFTER_S
    sent.return_value = False
    await loop._tell_about_stale_cycle()
    sent.return_value = True
    await loop._tell_about_stale_cycle()
    await loop._tell_about_stale_cycle()
    assert sent.await_count == 2


async def test_broken_notifier_does_not_stop_the_watch(now, sent, monkeypatch) -> None:
    loop = _loop()
    loop.running = True
    now.t += STALE_AFTER_S
    sent.side_effect = RuntimeError("boom")
    monkeypatch.setattr(scheduler, "_WATCH_EVERY_S", 0)
    task = asyncio.create_task(loop._run_cycle_watch())
    while sent.await_count < 2:
        await asyncio.sleep(0)
    loop.running = False
    await asyncio.wait_for(task, 1)


@pytest.mark.parametrize(("outcome", "expected"), [
    (None, None),
    ("no prices", "не отдал цены"),
    (aiohttp.ClientConnectionError("x"), "ClientConnectionError"),
])
async def test_run_cycle_says_why_it_did_no_work(monkeypatch, outcome, expected) -> None:
    loop = SnipingLoop.__new__(SnipingLoop)
    loop.empty_page_count = 0
    loop.deep_scan_counter = 0
    loop._cycle_problem = "from the cycle before"
    loop._connection_problem = ConnectionProblem()

    async def stage(ctx: CycleContext) -> CycleContext:
        if isinstance(outcome, Exception):
            raise outcome
        ctx.agg_prices = {} if outcome else {"A": {}}
        return ctx

    for name in ("prepare", "scan", "prefetch", "evaluate", "execute", "postprocess"):
        monkeypatch.setattr(core.SnipingLoop, f"_stage_{name}", staticmethod(stage))
    await loop.run_cycle("a8db")
    if expected is None:
        assert loop._cycle_problem is None
    else:
        assert expected in loop._cycle_problem


async def test_start_records_each_cycle(monkeypatch, sent) -> None:
    """The real start() with a cycle that raises, works, then says it got no prices."""
    seen: list[str | None] = []
    monkeypatch.setattr(CycleWatch, "end", lambda self, problem: seen.append(problem))
    loop = SnipingLoop(MagicMock(close=AsyncMock()))
    loop._cycle_problem = None
    outcomes = iter([RuntimeError("secret text"), None, "нет цен"])

    async def run_cycle(_game: str) -> None:
        outcome = next(outcomes, "end")
        if outcome == "end":
            loop.running = False
            raise asyncio.CancelledError
        if isinstance(outcome, Exception):
            raise outcome
        loop._cycle_problem = outcome

    loop.run_cycle = run_cycle  # type: ignore[method-assign]
    loop._publish_risk = AsyncMock()  # type: ignore[method-assign]
    loop._run_briefing_with_lifecycle = AsyncMock()  # type: ignore[method-assign]
    real_sleep = asyncio.sleep

    async def no_pause(seconds: float) -> None:
        await real_sleep(0)

    monkeypatch.setattr(loop, "_run_cycle_watch", AsyncMock())
    monkeypatch.setattr(loop, "_run_maintenance_loop", AsyncMock())
    monkeypatch.setattr(scheduler.asyncio, "sleep", no_pause)
    task = asyncio.create_task(loop.start())
    await asyncio.wait([task], timeout=10)
    assert task.done()
    assert len(seen) == 3
    assert "RuntimeError" in seen[0] and "secret text" not in seen[0]
    assert seen[1:] == [None, "нет цен"]


# --- /status -----------------------------------------------------------------------------------

async def test_status_shows_the_last_good_cycle(now) -> None:
    bot = BotState()
    assert (await bot.status())["cycle"] is None
    loop = _loop()
    loop.buy_halt = AsyncMock(return_value=None)  # type: ignore[method-assign]
    bot.is_running, bot.sniping_loop = True, loop
    assert (await bot.status())["cycle"] == "первый проход ещё не закончен"
    loop.cycle_watch.end(None)
    now.t += 130
    st = await bot.status()
    assert (st["cycle"], st["cycle_stale"]) == ("2 мин назад", False)
    assert "Последний успешный проход:* 2 мин назад" in format_status(True, cycle=st["cycle"])
    loop.cycle_watch.end("нет_цен")
    now.t += STALE_AFTER_S
    st = await bot.status()
    text = format_status(True, cycle=st["cycle"], cycle_stale=st["cycle_stale"])
    assert "🟠 RUNNING, but the cycles do not work" in text
    assert "не работает 12 мин: нет\\_цен" in text
    assert "🟢" not in text


# --- the restart -------------------------------------------------------------------------------

def _message() -> MagicMock:
    return MagicMock(answer=AsyncMock(), from_user=SimpleNamespace(id=1))


async def _greeting(monkeypatch) -> str:
    bot = MagicMock(get_me=AsyncMock(return_value=SimpleNamespace(username="u", id=2)), send_message=AsyncMock())
    monkeypatch.setattr(lifecycle, "_ADMIN_IDS", {1})
    await lifecycle.on_startup(bot)
    return bot.send_message.await_args.args[1]


@pytest.mark.parametrize("off", ["stop", "panic"])
async def test_greeting_follows_the_last_button(store, monkeypatch, off) -> None:
    monkeypatch.setattr(control, "state", MagicMock(start=AsyncMock(return_value=True), stop=AsyncMock(return_value=True)))
    monkeypatch.setattr(control, "_cancel_all_offers", AsyncMock(side_effect=RuntimeError))
    assert "Торговля выключена" in await _greeting(monkeypatch)
    await control.start_bot(_message(), 1)
    assert "Торговля стоит" in await _greeting(monkeypatch)
    if off == "stop":
        await control.stop_bot(_message(), 1)
    else:
        await control.cmd_panic(_message())
    assert "Торговля выключена" in await _greeting(monkeypatch)


async def test_shutdown_of_the_process_keeps_the_button(store, monkeypatch) -> None:
    await remember_trading(True)
    monkeypatch.setattr(lifecycle, "state", MagicMock(stop=AsyncMock(return_value=True)))
    monkeypatch.setattr(lifecycle, "_ADMIN_IDS", set())
    await lifecycle.on_shutdown(MagicMock(session=MagicMock(close=AsyncMock())))
    assert await trading_was_on() is True


async def test_broken_database_does_not_break_stop_or_the_greeting(monkeypatch) -> None:
    monkeypatch.setattr(price_db, "run_in_thread", AsyncMock(side_effect=OSError("disk")))
    monkeypatch.setattr(control, "state", MagicMock(stop=AsyncMock(return_value=True)))
    message = _message()
    await control.stop_bot(message, 1)
    assert "остановлена" in message.answer.await_args.args[0]
    assert "Торговля выключена" in await _greeting(monkeypatch)


# --- the outside check -------------------------------------------------------------------------

@pytest.mark.parametrize(("value", "expected"), [
    ("", None), ("  ", None), ("http://hc.example/secret", None), ("https://hc.example/secret", "https://hc.example/secret"),
])
async def test_only_https_address(monkeypatch, caplog, value, expected) -> None:
    monkeypatch.setenv("EXTERNAL_PING_URL", value)
    assert external_ping.ping_url() == expected
    assert "secret" not in caplog.text


async def test_healthy_unless_started_trading_does_not_work(now) -> None:
    bot = BotState()
    assert external_ping.is_healthy(bot) is True  # stopped by the owner
    bot.is_running, bot.sniping_loop = True, _loop()
    bot.sniping_task = MagicMock(done=lambda: False)
    assert external_ping.is_healthy(bot) is True
    now.t += STALE_AFTER_S
    assert external_ping.is_healthy(bot) is False
    bot.sniping_loop.cycle_watch.end(None)
    assert external_ping.is_healthy(bot) is True
    bot.sniping_task = MagicMock(done=lambda: True)
    assert external_ping.is_healthy(bot) is False


async def test_calls_the_address_and_never_logs_it(monkeypatch, caplog) -> None:
    from aiohttp import web

    calls: list[str] = []

    async def handler(request: web.Request) -> web.Response:
        calls.append(request.method)
        return web.Response(status=200 if len(calls) < 3 else 500)

    app = web.Application()
    app.router.add_get("/secret", handler)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]  # type: ignore[union-attr]
    monkeypatch.setattr(external_ping, "PING_EVERY_S", 0)
    healthy = MagicMock(return_value=True)
    monkeypatch.setattr(external_ping, "is_healthy", healthy)
    task = asyncio.create_task(external_ping.ping_forever(f"http://127.0.0.1:{port}/secret", BotState()))
    try:
        while len(calls) < 6:
            await asyncio.sleep(0.01)
        healthy.return_value = False
        await asyncio.sleep(0.05)
        count = len(calls)
        await asyncio.sleep(0.05)
        assert len(calls) == count
        healthy.return_value = True
        await runner.cleanup()  # nobody listens now
        await asyncio.sleep(0.05)
        assert not task.done()
    finally:
        task.cancel()
        await runner.cleanup()
    assert set(calls) == {"GET"}
    assert caplog.text.count("did not take the call") == 1
    assert "secret" not in caplog.text
