"""Entry point for the DMarket bot application."""

import asyncio
import atexit
import contextlib
import hashlib
import logging
import os
import signal
import sys
import time

# v15.5: uvloop — 2-4x faster event loop (Linux/macOS)
try:
    import uvloop
    uvloop.install()
except ImportError:
    pass  # fallback to default asyncio event loop
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

# Fix path: use project root relative to this file, not hardcoded D:\\ path
PROJECT_ROOT = Path(__file__).parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# ----------------------------------------------------------------------------
# Single-source-of-truth logging configuration (v12.5)
# ----------------------------------------------------------------------------
# The previous version called logging.basicConfig() here AND
# autonomous_scanner.setup_logging() added another handler to root, so every
# log message was emitted twice (234 KB / 30 min of duplicated text).
#
# Now: __main__ owns the logging setup. autonomous_scanner.setup_logging() is
# a no-op (it was historically called for side effects from the scanner
# module; we keep the function so the symbol still exists for back-compat).
# ----------------------------------------------------------------------------
LOG_FORMAT = "%(asctime)s - %(name)s - %(levelname)s - %(message)s"
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()
LOG_TO_FILE = os.getenv("LOG_TO_FILE", "true").lower() == "true"
LOG_FILE = PROJECT_ROOT / "logs" / "bot_24_7.log"
LOG_FILE_MAX_BYTES = int(os.getenv("LOG_FILE_MAX_BYTES", str(10 * 1024 * 1024)))
LOG_FILE_BACKUP_COUNT = int(os.getenv("LOG_FILE_BACKUP_COUNT", "5"))


def _configure_logging() -> None:
    """Configure root logger with exactly one console + one rotating file handler.

    Idempotent — safe to call multiple times (replaces existing handlers).

    v12.5: installs a SecurityAuditor log filter on every handler so
    any log line that contains a leaked secret is REDACTED before it
    hits disk or stdout. Belt-and-suspenders defense — even if some
    other code path accidentally logs an API key, it won't make it
    to the log file or the Telegram notifier.
    """
    root = logging.getLogger()
    root.setLevel(LOG_LEVEL)

    # Remove any pre-existing handlers (avoid duplication on restart / reload).
    for h in list(root.handlers):
        root.removeHandler(h)

    formatter = logging.Formatter(LOG_FORMAT)

    # v12.5: Security filter — scrubs secrets from every log line.
    try:
        from src.risk.security_auditor import SecurityAuditor
        security_filter = SecurityAuditor.as_logging_filter()
    except Exception:
        security_filter = None

    console = logging.StreamHandler()
    console.setFormatter(formatter)
    console.setLevel(LOG_LEVEL)
    if security_filter is not None:
        console.addFilter(security_filter)
    root.addHandler(console)

    if LOG_TO_FILE:
        try:
            LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
            rotating = RotatingFileHandler(
                LOG_FILE,
                maxBytes=LOG_FILE_MAX_BYTES,
                backupCount=LOG_FILE_BACKUP_COUNT,
                encoding="utf-8",
            )
            rotating.setFormatter(formatter)
            rotating.setLevel(LOG_LEVEL)
            if security_filter is not None:
                rotating.addFilter(security_filter)
            root.addHandler(rotating)
        except Exception as e:
            # Don't crash the bot if disk is full or perms are bad; just
            # warn once and continue with console logging.
            print(f"WARNING: could not open log file {LOG_FILE}: {e}", file=sys.stderr)

    # Reduce noise from third-party libs (aiohttp access logs are spammy).
    logging.getLogger("aiohttp.access").setLevel(logging.WARNING)
    logging.getLogger("aiogram.event").setLevel(logging.WARNING)


_configure_logging()
logger = logging.getLogger(__name__)

RETRY_DELAY_S = 5
MAX_RETRY_DELAY_S = 300  # Cap backoff at 5 minutes

# v15.6: Module-level shutdown flag for graceful shutdown
_shutdown_requested = False


async def _run_trading_loop() -> None:
    """Inner trading loop — imported lazily to avoid circular imports."""
    from src.core.autonomous_scanner import run_autonomous_scanner as bot_main
    try:
        await bot_main()
    except SystemExit:
        # v15.6: Catch SystemExit from fatal_exit() and re-raise
        # so run_bot() can handle it gracefully
        raise
    except asyncio.CancelledError:
        # v15.6: Catch CancelledError and re-raise
        raise


def _stop_on_signals() -> None:
    """SIGINT and SIGTERM cancel the running task: its ``finally`` blocks stop the bot.

    ``loop.add_signal_handler`` wakes the loop. The old ``signal.signal`` handler asked for
    ``asyncio.current_task()``, which is None while the loop sleeps, so nothing was cancelled.
    """
    loop = asyncio.get_running_loop()
    task = asyncio.current_task()
    assert task is not None  # called from run_bot

    def stop(name: str) -> None:
        global _shutdown_requested
        if _shutdown_requested:  # a second cancel would interrupt the shutdown itself
            logger.info("Received %s, already stopping...", name)
            return
        logger.info("Received %s, shutting down gracefully...", name)
        _shutdown_requested = True
        task.cancel()

    for sig in (signal.SIGINT, signal.SIGTERM):
        with contextlib.suppress(NotImplementedError):  # Windows: Ctrl+C raises KeyboardInterrupt
            loop.add_signal_handler(sig, stop, sig.name)


async def _cancel_pending_tasks() -> None:
    """Cancel all other asyncio tasks and wait for them to finish."""
    try:
        logger.info("Graceful shutdown: cancelling pending tasks...")
        # Get all tasks except the current one
        current_task = asyncio.current_task()
        tasks = [t for t in asyncio.all_tasks() if t is not current_task and not t.done()]
        if tasks:
            logger.info(f"Cancelling {len(tasks)} pending tasks...")
            for task in tasks:
                task.cancel()
            # Wait for all tasks to finish with timeout
            try:
                await asyncio.wait(tasks, timeout=10.0, return_when=asyncio.ALL_COMPLETED)
            except asyncio.TimeoutError:
                logger.warning("Some tasks did not finish within 10s timeout")
            except Exception as e:
                logger.debug(f"Error waiting for tasks: {e}")
        logger.info("Graceful shutdown complete.")
    except RuntimeError as e:
        # Event loop is already closed — can't cancel tasks
        logger.debug(f"Graceful shutdown skipped (event loop closing): {e}")
    except Exception as e:
        logger.debug(f"Graceful shutdown error: {e}")


async def _start_services() -> Any:
    """Start what runs beside the trading loop. Returns the runner of the health server, if any."""
    from src.telegram.notifier import notifier as _notifier

    await _notifier.start_pending()  # неотправленное до перезапуска уходит первым
    # v12.7: Optional HTTP /healthz + /readyz + /metrics server. Starts
    # only when HEALTH_PORT is set in the env. Defaults OFF so we don't
    # expose the port to the network unless an operator wants it. The
    # watchdog can then curl /readyz instead of reading the heartbeat
    # file.
    from src.utils.health_server import health_state, is_enabled, start_health_server
    health_runner = None
    if is_enabled():
        health_runner = await start_health_server()
    health_state.set_shutting_down(False)

    # v14.5: Config hot-reload — watch .env for changes
    from src.utils.config_watcher import config_watcher
    await config_watcher.start()

    # v14.5: Live shadow mode (paper trading alongside real bot)
    from src.core.live_shadow import live_shadow
    live_shadow.start()
    return health_runner


async def _stop_services(health_runner: Any) -> None:
    """Cancel pending tasks, then stop everything that _start_services started."""
    from src.core.live_shadow import live_shadow
    from src.telegram.notifier import notifier
    from src.utils.config_watcher import config_watcher
    from src.utils.health_server import health_state, stop_health_server

    await _cancel_pending_tasks()
    # Mark as shutting down BEFORE stopping the server so the
    # endpoint reports 503 during the brief drain window (lets
    # any monitoring dashboard know the bot is going down).
    health_state.set_shutting_down(True)
    if health_runner is not None:
        await stop_health_server(health_runner)
    await config_watcher.stop()
    await notifier.close()
    live_shadow.stop()


async def _restart_until_stopped() -> None:
    """Start the trading loop again after every crash, with a growing pause, until a stop."""
    retry_delay = RETRY_DELAY_S
    consecutive_crashes = 0

    while True:
        # v15.6: Check shutdown flag
        if _shutdown_requested:
            logger.info("Shutdown requested. Exiting cleanly...")
            return

        try:
            logger.info("Starting DMarket trading bot...")
            await _run_trading_loop()
            if _shutdown_requested:
                continue  # the check at the top of the loop ends it
            # If bot_main returns normally (shouldn't happen), restart
            logger.warning(
                "Bot main loop exited unexpectedly. Restarting in %ss...",
                retry_delay,
            )
            consecutive_crashes = 0
            retry_delay = RETRY_DELAY_S  # reset after successful run
        except KeyboardInterrupt:
            logger.info("Bot stopped by user (KeyboardInterrupt).")
            return
        except asyncio.CancelledError:
            logger.info("Bot task cancelled. Shutting down gracefully...")
            return
        except SystemExit as e:
            logger.info(f"SystemExit({e.code}). Shutting down...")
            raise  # Re-raise to exit the loop
        except Exception as e:
            consecutive_crashes += 1
            logger.exception(
                "Bot crashed with error: %s. Restarting in %ss (crash #%d)...",
                e,
                retry_delay,
                consecutive_crashes,
            )
            # Exponential backoff capped at 5 min; reset on first success
            retry_delay = min(retry_delay * 2, MAX_RETRY_DELAY_S)

        await asyncio.sleep(retry_delay)
        logger.info("Restarting bot...")


async def run_bot() -> None:
    """Runs the bot until it is told to stop: guard, services, trading loop, shutdown."""
    from src.utils.live_guard import force_dry_run_outside_production

    _stop_on_signals()

    # Honor the safe-default from .env; refuse to start in production mode
    # if the env is misconfigured.
    force_dry_run_outside_production()

    health_runner = await _start_services()
    try:
        await _restart_until_stopped()
    finally:
        await _stop_services(health_runner)


def _lock_checksum(pid: str) -> str:
    return hashlib.sha256(f"{pid}\n".encode()).hexdigest()[:16]


def _exit_if_already_running(lock_file: Path) -> None:
    """Exit with code 1 when the lock belongs to another live process. A stale lock is ignored."""
    if not lock_file.exists():
        return
    try:
        lines = lock_file.read_text(encoding="utf-8").strip().split("\n")
        pid_str = lines[0].strip()
        stored_hash = lines[2].strip() if len(lines) > 2 else ""

        # v12.9: Integrity check — verify the stored hash
        if stored_hash and stored_hash != _lock_checksum(pid_str):
            logger.warning("Lock file integrity check FAILED (tampered?). Overwriting.")
            return

        import psutil
        if not (pid_str.isdigit() and psutil.pid_exists(int(pid_str))):
            return
        other_pid = int(pid_str)
        if other_pid == os.getpid():
            logger.warning("Lock file points to our own PID; reusing.")
            return
        try:
            p = psutil.Process(other_pid)
            cmd = " ".join(p.cmdline()[:3]) if p.cmdline() else "?"
            logger.error("Bot already running with PID %s (%s). Exiting.", other_pid, cmd)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            logger.error("Bot already running with PID %s. Exiting.", other_pid)
        sys.exit(1)
    except Exception as e:
        logger.warning("Could not read lock file: %s. Proceeding.", e)


def _write_lock(lock_file: Path) -> None:
    """Our PID, the start time and a checksum, readable only by the owner."""
    pid = str(os.getpid())
    lock_file.write_text(f"{pid}\n{int(time.time())}\n{_lock_checksum(pid)}\n", encoding="utf-8")
    lock_file.chmod(0o600)


def _remove_own_lock(lock_file: Path) -> None:
    """Remove the lock unless another process has taken it."""
    try:
        if lock_file.exists():
            current = lock_file.read_text(encoding="utf-8").split("\n")[0].strip()
            if current == str(os.getpid()):
                lock_file.unlink()
    except OSError as e:
        logger.debug(f"Lock file cleanup failed: {e}")


def main() -> None:
    """Main entry point with lock file protection."""
    lock_file = PROJECT_ROOT / "bot.lock"
    try:
        _exit_if_already_running(lock_file)  # prevent double-start
        _write_lock(lock_file)
        atexit.register(_remove_own_lock, lock_file)

        # Start the bot (infinite restart loop, not recursion). It stops on SIGINT and SIGTERM
        # (_stop_on_signals); the lock file goes only after that, in the finally below.
        asyncio.run(run_bot())

    except (KeyboardInterrupt, asyncio.CancelledError):
        logger.info("Bot stopped by user.")
    except Exception as e:
        logger.exception("Critical startup error: %s", e)
    finally:
        _remove_own_lock(lock_file)


if __name__ == "__main__":
    main()
