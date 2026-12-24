"""`src/__main__.py`: restart after a crash, order of the shutdown, the lock against a second start.

The tests describe the behaviour from before run_bot and main were split (2026-12-24).
"""

from __future__ import annotations

import asyncio
import hashlib
import importlib
import logging
import os
import signal
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from src.core.live_shadow import live_shadow
from src.telegram.notifier import notifier
from src.utils import health_server, live_guard
from src.utils.config_watcher import config_watcher


@pytest.fixture
def entry(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[ModuleType]:
    """A fresh copy of the module. Its import replaces the root log handlers and the loop policy."""
    monkeypatch.setenv("LOG_TO_FILE", "false")
    monkeypatch.setitem(sys.modules, "uvloop", None)  # ImportError: the policy stays as it is
    monkeypatch.delitem(sys.modules, "src.__main__", raising=False)
    root = logging.getLogger()
    handlers, level = list(root.handlers), root.level
    module = importlib.import_module("src.__main__")
    root.handlers[:] = handlers
    root.setLevel(level)
    monkeypatch.setattr(module, "PROJECT_ROOT", tmp_path)
    yield module
    sys.modules.pop("src.__main__", None)


@pytest.fixture
def calls(entry: ModuleType, monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    """Everything around the trading loop is replaced by a record of its call."""
    log: list[Any] = []

    def sync(name: str) -> Callable[..., None]:
        return lambda *a: log.append((name, *a) if a else name)

    def coro(name: str, result: Any = None) -> Callable[..., Any]:
        async def call(*a: Any) -> Any:
            log.append((name, *a) if a else name)
            return result
        return call

    real_sleep = asyncio.sleep

    async def sleep(delay: float, *_: Any) -> None:
        log.append(("sleep", delay))
        await real_sleep(0)

    monkeypatch.setattr(entry, "_stop_on_signals", sync("signals"))
    monkeypatch.setattr(live_guard, "force_dry_run_outside_production", sync("guard"))
    monkeypatch.setattr(health_server, "is_enabled", lambda: True)
    monkeypatch.setattr(health_server, "start_health_server", coro("health on", "runner"))
    monkeypatch.setattr(health_server, "stop_health_server", coro("health off"))
    monkeypatch.setattr(health_server.health_state, "set_shutting_down", sync("shutting down"))
    monkeypatch.setattr(config_watcher, "start", coro("watcher on"))
    monkeypatch.setattr(config_watcher, "stop", coro("watcher off"))
    monkeypatch.setattr(live_shadow, "start", sync("shadow on"))
    monkeypatch.setattr(live_shadow, "stop", sync("shadow off"))
    monkeypatch.setattr(notifier, "close", coro("notifier off"))
    monkeypatch.setattr(asyncio, "sleep", sleep)
    return log


START = ["signals", "guard", "health on", ("shutting down", False), "watcher on", "shadow on"]
STOP = [("shutting down", True), ("health off", "runner"), "watcher off", "notifier off", "shadow off"]


def trading_loop(entry: ModuleType, monkeypatch: pytest.MonkeyPatch, outcomes: list[Any]) -> None:
    """Each start of the trading loop takes the next outcome: an exception, or None for a return."""
    steps = iter(outcomes)

    async def run() -> None:
        outcome = next(steps)
        if outcome is not None:
            raise outcome

    monkeypatch.setattr(entry, "_run_trading_loop", run)


# --- run_bot ---------------------------------------------------------------


@pytest.mark.parametrize("last", [KeyboardInterrupt(), asyncio.CancelledError()])
async def test_a_stop_ends_the_bot_in_a_fixed_order(
    entry: ModuleType, calls: list[Any], monkeypatch: pytest.MonkeyPatch, last: BaseException
) -> None:
    trading_loop(entry, monkeypatch, [last])
    await entry.run_bot()
    assert calls == START + STOP


async def test_a_fatal_exit_keeps_its_code_and_still_stops_everything(
    entry: ModuleType, calls: list[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    trading_loop(entry, monkeypatch, [SystemExit(3)])
    # Raised inside a task, SystemExit would also stop the event loop of the test: caught here.
    with pytest.raises(SystemExit) as stop:
        await entry.run_bot()
    assert stop.value.code == 3
    assert calls == START + STOP


async def test_the_pause_doubles_after_each_crash_up_to_five_minutes(
    entry: ModuleType, calls: list[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    trading_loop(entry, monkeypatch, [RuntimeError("x")] * 7 + [KeyboardInterrupt()])
    await entry.run_bot()
    # The pause is doubled before the sleep, so the first one is 10 s, not the 5 s of the log line.
    assert [c[1] for c in calls if c[0] == "sleep"] == [10, 20, 40, 80, 160, 300, 300]


async def test_a_normal_return_is_a_restart_after_five_seconds(
    entry: ModuleType, calls: list[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    trading_loop(entry, monkeypatch, [RuntimeError("x")] * 3 + [None, RuntimeError("x"), KeyboardInterrupt()])
    await entry.run_bot()
    assert [c[1] for c in calls if c[0] == "sleep"] == [10, 20, 40, 5, 10]


async def test_no_restart_when_a_stop_was_requested(
    entry: ModuleType, calls: list[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    async def run() -> None:
        entry._shutdown_requested = True

    monkeypatch.setattr(entry, "_run_trading_loop", run)
    await entry.run_bot()
    assert calls == START + STOP


async def test_without_the_health_server_nothing_is_started_or_stopped(
    entry: ModuleType, calls: list[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(health_server, "is_enabled", lambda: False)
    trading_loop(entry, monkeypatch, [KeyboardInterrupt()])
    await entry.run_bot()
    assert calls == [c for c in START + STOP if c not in ("health on", ("health off", "runner"))]


async def test_live_trading_refused_by_the_guard_starts_nothing(
    entry: ModuleType, calls: list[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse() -> None:
        raise RuntimeError("not production")

    monkeypatch.setattr(live_guard, "force_dry_run_outside_production", refuse)
    with pytest.raises(RuntimeError, match="not production"):
        await entry.run_bot()
    assert calls == ["signals"]


async def test_background_tasks_are_cancelled_before_the_services_stop(
    entry: ModuleType, calls: list[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    started = asyncio.Event()

    async def background() -> None:
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            calls.append("background cancelled")

    async def run() -> None:
        entry_task.append(asyncio.create_task(background()))
        await started.wait()
        raise asyncio.CancelledError

    entry_task: list[asyncio.Task[None]] = []
    monkeypatch.setattr(entry, "_run_trading_loop", run)
    await entry.run_bot()
    assert calls == [*START, "background cancelled", *STOP]
    assert entry_task[0].cancelled()


async def test_the_second_signal_does_not_interrupt_the_shutdown(
    entry: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    handlers: dict[int, Callable[[], None]] = {}
    loop = asyncio.get_running_loop()
    monkeypatch.setattr(
        loop, "add_signal_handler", lambda sig, f, *a: handlers.__setitem__(sig, lambda: f(*a)), raising=False
    )
    cancels: list[int] = []

    async def bot() -> None:
        entry._stop_on_signals()
        handlers[signal.SIGTERM]()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            cancels.append(1)
            handlers[signal.SIGINT]()
            await asyncio.sleep(0)  # a second cancel would arrive here

    await asyncio.wait_for(asyncio.create_task(bot()), timeout=5)
    assert set(handlers) == {signal.SIGINT, signal.SIGTERM}
    assert cancels == [1]


# --- main ------------------------------------------------------------------


def lock_text(pid: object, checksum: str | None = None) -> str:
    return f"{pid}\n1\n{checksum or hashlib.sha256(f'{pid}\n'.encode()).hexdigest()[:16]}\n"


@pytest.fixture
def start(entry: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Callable[..., str | None]:
    """Runs main(). Returns the lock as run_bot saw it, None when the bot was not started."""
    at_exit: list[Callable[[], None]] = []
    monkeypatch.setattr("atexit.register", lambda f, *a: at_exit.append(lambda: f(*a)))

    def run(error: BaseException | None = None) -> str | None:
        seen: list[str] = []

        async def bot() -> None:
            lock = tmp_path / "bot.lock"
            seen.append(lock.read_text(encoding="utf-8"))
            assert lock.stat().st_mode & 0o777 == 0o600
            if error is not None:
                raise error

        monkeypatch.setattr(entry, "run_bot", bot)
        try:
            entry.main()
        finally:
            for f in at_exit:
                f()  # harmless when the lock is already gone
        return seen[0] if seen else None

    return run


def test_the_lock_holds_our_pid_and_goes_after_the_stop(start: Callable[..., str | None], tmp_path: Path) -> None:
    lock = start()
    assert lock is not None
    pid, _, checksum = lock.split()
    assert pid == str(os.getpid())
    assert checksum == lock_text(pid).split()[2]
    assert not (tmp_path / "bot.lock").exists()


@pytest.mark.parametrize("error", [KeyboardInterrupt(), asyncio.CancelledError(), RuntimeError("x")])
def test_an_error_in_the_bot_ends_main_quietly_and_removes_the_lock(
    start: Callable[..., str | None], tmp_path: Path, error: BaseException
) -> None:
    assert start(error) is not None
    assert not (tmp_path / "bot.lock").exists()


def test_a_fatal_exit_reaches_the_shell(start: Callable[..., str | None], tmp_path: Path) -> None:
    with pytest.raises(SystemExit) as stop:
        start(SystemExit(3))
    assert stop.value.code == 3
    assert not (tmp_path / "bot.lock").exists()


def test_a_second_bot_does_not_start_and_leaves_the_lock(
    start: Callable[..., str | None], tmp_path: Path
) -> None:
    running = lock_text(os.getppid())  # a live process that is not this one
    (tmp_path / "bot.lock").write_text(running, encoding="utf-8")
    with pytest.raises(SystemExit) as stop:
        start()
    assert stop.value.code == 1
    assert (tmp_path / "bot.lock").read_text(encoding="utf-8") == running


@pytest.mark.parametrize(
    "old",
    [
        lock_text(2**22 + 1),  # above the largest pid of Linux: the process is gone
        lock_text(os.getpid()),
        lock_text("abc"),
        "",
        lock_text(os.getppid(), "0" * 16),  # the checksum does not fit
    ],
    ids=["dead", "own", "not a number", "empty", "changed by hand"],
)
def test_a_stale_or_broken_lock_is_replaced(start: Callable[..., str | None], tmp_path: Path, old: str) -> None:
    (tmp_path / "bot.lock").write_text(old, encoding="utf-8")
    lock = start()
    assert lock is not None
    assert lock.split()[0] == str(os.getpid())
    assert not (tmp_path / "bot.lock").exists()


def test_an_old_lock_without_a_checksum_still_stops_a_second_start(
    start: Callable[..., str | None], tmp_path: Path
) -> None:
    (tmp_path / "bot.lock").write_text(f"{os.getppid()}\n", encoding="utf-8")
    with pytest.raises(SystemExit):
        start()


def test_the_lock_of_another_process_is_not_removed(
    entry: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    lock = tmp_path / "bot.lock"

    async def bot() -> None:
        lock.write_text(lock_text(1), encoding="utf-8")

    monkeypatch.setattr("atexit.register", lambda f, *a: None)
    monkeypatch.setattr(entry, "run_bot", bot)
    entry.main()
    assert lock.read_text(encoding="utf-8") == lock_text(1)
