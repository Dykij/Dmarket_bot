"""
state.py — Configuration, access control, and bot state.

Contains:
- `_load_config()` — validate and load TELEGRAM_BOT_TOKEN + TELEGRAM_ADMIN_IDS from .env
- `_TOKEN`, `_ADMIN_IDS` — module-level config constants (set of ints)
- `is_admin(user_id)` — access control check
- `BotState` — thread-safe state container for the sniping loop + DMarket client
- `state` — singleton instance of BotState

Supports multiple admin IDs via TELEGRAM_ADMIN_IDS (comma-separated)
with TELEGRAM_ADMIN_ID as legacy fallback.

Imported as: from src.telegram.control_bot import state, is_admin, BotState, _TOKEN, _ADMIN_IDS
"""

import asyncio
import logging
import os

from src.api.dmarket_api_client import DMarketAPIClient
from src.config import Config
from src.db.price_history import price_db

# Phase 1: Feature-flag selection (mirrors autonomous_scanner.py).
# v12.0 SnipingLoop = batched DMarket endpoints + selective oracle top-K.
# Legacy v10.0 = per-item oracle, exceeds Starter 50K/month quota.
if Config.USE_V12_LOOP:
    from src.core.target_sniping.core import SnipingLoop
else:
    from src.core.target_sniping import SnipingLoop

logger = logging.getLogger("TelegramControl.state")


# ============================================================
# Configuration loading
# ============================================================
def _load_config() -> tuple[str | None, set[int]]:
    """Load token + admin ids; returns (token, admin_ids_set).

    Reads TELEGRAM_ADMIN_IDS (comma-separated) and TELEGRAM_CHAT_ID
    (legacy single ID). All valid IDs are merged into the admin set.

    Raises ValueError if token is missing or no valid admin ID found.
    """
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    admin_ids: set[int] = set()

    # Read comma-separated admin IDs (primary)
    admin_ids_str = os.getenv("TELEGRAM_ADMIN_IDS", "")
    for part in admin_ids_str.split(","):
        part = part.strip()
        if part:
            try:
                admin_ids.add(int(part))
            except (TypeError, ValueError):
                logger.warning(f"Ignoring non-numeric TELEGRAM_ADMIN_IDS entry: {part!r}")

    # Legacy single admin ID (fallback)
    legacy_id_str = os.getenv("TELEGRAM_ADMIN_ID", "")
    if legacy_id_str and legacy_id_str.strip():
        try:
            admin_ids.add(int(legacy_id_str.strip()))
        except (TypeError, ValueError):
            logger.warning(f"Ignoring non-numeric TELEGRAM_ADMIN_ID: {legacy_id_str!r}")

    if not token or token.strip() == "":
        raise ValueError("TELEGRAM_BOT_TOKEN not set in .env!")
    if not admin_ids:
        raise ValueError(
            "No valid admin IDs found. "
            "Set TELEGRAM_ADMIN_IDS (comma-separated) or TELEGRAM_ADMIN_ID in .env!"
        )
    return token.strip(), admin_ids


# Module-level: validate eagerly, expose constants. Never sys.exit() — just log.
try:
    _TOKEN, _ADMIN_IDS = _load_config()
    logger.info(f"Configuration loaded (admins={len(_ADMIN_IDS)})")
except Exception as e:
    logger.error(f"Configuration error: {e}", exc_info=True)
    logger.error(
        "Please create a .env file with TELEGRAM_BOT_TOKEN and "
        "TELEGRAM_ADMIN_IDS (comma-separated) or TELEGRAM_ADMIN_ID"
    )
    _TOKEN = ""
    _ADMIN_IDS = set()  # no admin access on misconfiguration (fail-closed)


# ============================================================
# Access control
# ============================================================
def is_admin(user_id: int) -> bool:
    """Check if user is in the configured admin set.

    Supports multiple admin IDs via TELEGRAM_ADMIN_IDS (comma-separated)
    and legacy TELEGRAM_ADMIN_ID for backward compatibility.
    """
    return user_id in _ADMIN_IDS


def _report_loop_end(task: asyncio.Task) -> None:
    """Tell the admin that the loop died: until then STATUS showed RUNNING."""
    if task.cancelled() or (error := task.exception()) is None:
        return
    logger.error("Sniping loop crashed", exc_info=error)
    from src.telegram.notifier import notifier

    alert = asyncio.get_running_loop().create_task(
        notifier.crash(f"Sniping loop stopped: {type(error).__name__}. Details are in the log.")
    )
    _ALERTS.add(alert)
    alert.add_done_callback(_ALERTS.discard)


_ALERTS: set[asyncio.Task] = set()

_TRADING_KEY = "trading_switched_on"  # scanning_state


async def remember_trading(on: bool) -> None:
    """Keep the owner's last START, STOP or PANIC for the greeting after a restart. Never raises."""
    try:
        await price_db.run_in_thread(price_db.save_state, _TRADING_KEY, "1" if on else "0")
    except Exception as e:
        logger.warning("START/STOP was not saved: %s: %s", type(e).__name__, e)


async def trading_was_on() -> bool:
    """True when the owner had trading on and the process ended without STOP."""
    try:
        return await price_db.run_in_thread(price_db.get_state, _TRADING_KEY) == "1"
    except Exception as e:
        logger.warning("The last START/STOP was not read: %s: %s", type(e).__name__, e)
        return False


# ============================================================
# BotState — thread-safe state container
# ============================================================
class BotState:
    """Container for the sniping loop + flags with a single asyncio.Lock.

    Manages:
    - is_running: True when the sniping loop is active
    - sniping_loop: the SnipingLoop instance
    - sniping_task: the asyncio.Task running the loop
    - client: shared DMarketAPIClient (reused by PANIC to avoid duplicate calls)

    All mutations go through `lock` for thread safety.
    """

    def __init__(self) -> None:
        self.lock = asyncio.Lock()
        self.sniping_loop: SnipingLoop | None = None
        self.sniping_task: asyncio.Task | None = None
        self.is_running: bool = False
        self.client: DMarketAPIClient | None = None

    async def start(self) -> bool:
        """Start the sniping loop. Returns True if started, False if already running."""
        async with self.lock:
            if self.is_running:
                if not self._crashed():
                    return False
                await self._release()
            from .resilience import get_dmarket_secret
            self.client = DMarketAPIClient(Config.PUBLIC_KEY, get_dmarket_secret())
            self.sniping_loop = SnipingLoop(client=self.client)
            self.is_running = True
            self.sniping_task = asyncio.create_task(self.sniping_loop.start())
            self.sniping_task.add_done_callback(_report_loop_end)
            return True

    async def stop(self) -> bool:
        """Stop the sniping loop. Returns True if stopped, False if not running."""
        async with self.lock:
            if not self.is_running:
                return False
            await self._release()
            return True

    def _crashed(self) -> bool:
        """The loop ended by itself (it never returns while it works)."""
        return self.is_running and self.sniping_task is not None and self.sniping_task.done()

    async def _release(self) -> None:
        """Stop the task and close the client. The caller holds the lock."""
        self.is_running = False
        if self.sniping_task:
            self.sniping_task.cancel()
            try:
                await self.sniping_task
            except asyncio.CancelledError:
                pass
            except Exception:
                # A loop that had crashed used to break /stop_bot and /panic here
                logger.exception("The sniping loop had ended with an error")
            self.sniping_task = None
        if self.client:
            try:
                await self.client.close()
            except Exception:
                logger.exception("Error closing client")
            self.client = None
        self.sniping_loop = None

    async def status(self) -> dict:
        """Return a snapshot of current state."""
        async with self.lock:
            running = self.is_running and not self._crashed()
            loop = self.sniping_loop if running else None
            snapshot: dict = {
                "is_running": running,
                "crashed": self._crashed(),
                "has_task": self.sniping_task is not None,
                "has_client": self.client is not None,
            }
        # Reads the DB: not under the lock, /stop_bot and /panic wait for it
        halt = await loop.buy_halt() if loop else None
        watch = getattr(loop, "cycle_watch", None)
        return snapshot | {
            "buy_halt": halt.full_text if halt else None,
            "cycle": watch.describe() if watch else None,
            "cycle_stale": bool(watch and watch.is_stale),
        }


# Module-level singleton (used by handlers and lifecycle)
state = BotState()
