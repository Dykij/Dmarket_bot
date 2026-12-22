"""
resilience.py — Error handling decorators and retry utilities.

Provides:
- safe_call: wraps a handler so exceptions are reported to the user, not the dispatcher
- tell / ack: a message or an answer to a press whose failure must not stop the action
- press_is_fresh: a press that sells must not run late
- edit_text / show_result: change the bot's message; a result is sent anew if that fails
- SALE_LOCK: one sale from Telegram at a time
- retry_async: exponential backoff for retriable errors
- read_db: a database read that does not hold up the trading cycle
- dmarket_client: async context manager that creates + closes DMarketAPIClient safely

v15.2: Uses tenacity for retry logic.
"""

import asyncio
import functools
import logging
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any

from aiogram import types
from aiogram.exceptions import TelegramBadRequest

from src.api.dmarket_api_client import DMarketAPIClient
from src.config import Config
from src.core.cash import with_simulated_trades

logger = logging.getLogger("TelegramControl.resilience")


def safe_call(func: Callable[..., Awaitable[Any]]) -> Callable[..., Awaitable[Any]]:
    """Wrap a handler so any uncaught exception is logged and reported to the user.

    CVE-2026-32982: NEVER send the raw exception string to the user.
    Exception messages can leak file paths, API keys, and internal state.
    The full traceback is logged server-side for debugging.

    Searches the args for an aiogram Message / CallbackQuery, or a duck-typed
    object with an `answer()` method. Reports the error to that object.

    Failure to deliver the error message is silently logged — never raises.
    """

    @functools.wraps(func)
    async def wrapper(*args, **kwargs):
        try:
            return await func(*args, **kwargs)
        except Exception as e:
            logger.exception(f"Unhandled error in {func.__name__}: {e}")
            # Find the message-like object to reply to (real aiogram types or duck-typed mocks)
            message = None
            callback_obj = None
            for a in args:
                if isinstance(a, types.Message):
                    message = a
                    break
                if isinstance(a, types.CallbackQuery):
                    callback_obj = a
                    message = a.message
                    break
                # Duck-typed fallback (for unit tests)
                if hasattr(a, "answer") and callable(getattr(a, "answer", None)):
                    message = a
                    break
            try:
                err_text = "❌ Internal error.\n\nCheck logs for details."
                if message:
                    await message.answer(err_text)
                if callback_obj is not None:
                    await callback_obj.answer("❌ Error", show_alert=True)
            except Exception:
                logger.exception("Failed to send error message to user")
    return wrapper


async def edit_text(
    message: types.Message, text: str, reply_markup: types.InlineKeyboardMarkup | None = None
) -> None:
    """Replace the text of the bot's message; Telegram refuses an edit that changes nothing."""
    try:
        await message.edit_text(text, reply_markup=reply_markup)
    except TelegramBadRequest as e:
        if "message is not modified" not in e.message:
            raise


async def tell(sending: Awaitable[Any]) -> bool:
    """Send something the action does not depend on: a failure is logged, not raised."""
    try:
        await sending
        return True
    except Exception as e:
        logger.warning("Telegram did not take a message: %s", e)
        return False


async def ack(callback: types.CallbackQuery) -> None:
    """Stop the spinner of the button. Telegram refuses a late answer; the button must work anyway."""
    await tell(callback.answer())


async def press_is_fresh(callback: types.CallbackQuery) -> bool:
    """For buttons that sell: a press Telegram calls too old was made at other prices, do not run it."""
    try:
        await callback.answer()
        return True
    except TelegramBadRequest as e:
        logger.warning("An old press was not executed: %s", e)
        if isinstance(callback.message, types.Message):
            await callback.message.answer("⌛ This press arrived too late and was NOT executed. Send the command again.")
        return False


async def show_result(message: types.Message, text: str) -> None:
    """The outcome of an action: in place of the bot's message, or as a new one if the edit fails."""
    try:
        await edit_text(message, text)
    except Exception as e:
        logger.warning("The result could not replace the message, sending a new one: %s", e)
        await message.answer(text)


# /liquidate, /sell and SELL-TOP take the same items: two at once could list one item twice
SALE_LOCK = asyncio.Lock()
SALE_RUNNING = "⏳ Another sale is already running. Wait for its result."


async def retry_async(
    coro_factory: Callable[[], Awaitable[Any]],
    *,
    max_attempts: int = 3,
    base_delay: float = 1.0,
    max_delay: float = 8.0,
    operation: str = "API call",
) -> Any:
    """Run an async callable with exponential backoff.

    Retriable exceptions: TimeoutError, ConnectionError, OSError, aiohttp.ClientError.
    Other exceptions fail fast (re-raised immediately).

    v15.2: Uses tenacity for consistent retry behavior.
    """
    import aiohttp
    import tenacity

    @tenacity.retry(
        retry=tenacity.retry_if_exception_type(
            (TimeoutError, ConnectionError, OSError, aiohttp.ClientError)
        ),
        stop=tenacity.stop_after_attempt(max_attempts),
        wait=tenacity.wait_exponential(multiplier=base_delay, max=max_delay),
        before_sleep=tenacity.before_sleep_log(logger, 30),  # WARNING level
        reraise=True,
    )
    async def _do_retry() -> Any:
        return await coro_factory()

    try:
        return await _do_retry()
    except (TimeoutError, ConnectionError, OSError, aiohttp.ClientError) as e:
        logger.error(f"{operation} failed after {max_attempts} attempts: {e}", exc_info=True)
        raise
    except Exception as e:
        logger.error(f"{operation} non-retriable error: {e}", exc_info=True)
        raise


def get_dmarket_secret() -> str:
    """Get DMarket secret key from vault (prod) or Config (dev).

    Centralized to avoid 4+ copy-pasted implementations.
    """
    from src.utils.vault import vault
    return (
        vault.get_dmarket_secret()
        if hasattr(vault, "get_dmarket_secret")
        else Config.SECRET_KEY
    )


@asynccontextmanager
async def dmarket_client():
    """Async context manager that creates + closes DMarketAPIClient safely.

    Uses vault for secret key (falls back to Config.SECRET_KEY in dev).
    See state.py:start() for the same pattern.

    Example:
        async with dmarket_client() as client:
            balance = await retry_async(
                lambda: client.get_real_balance(),
                operation="balance",
            )
    """
    secret = get_dmarket_secret()
    client = DMarketAPIClient(Config.PUBLIC_KEY, secret)
    try:
        yield client
    finally:
        try:
            await client.close()
        except Exception:
            logger.exception("Error closing DMarket client")


async def read_db(fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    """Read the database off the event loop: the trading cycle runs on the same loop."""
    from src.db.price_history import price_db

    return await price_db.run_in_thread(fn, *args, **kwargs)


async def fetch_equity() -> tuple[float, dict[str, float]]:
    """(balance reported by DMarket, equity). In DRY_RUN the equity counts the simulated trades."""
    from src.db.price_history import price_db

    async with dmarket_client() as client:
        balance = float(await retry_async(lambda: client.get_real_balance(), operation="balance"))
        cash = await with_simulated_trades(client, balance)
        equity = await read_db(price_db.get_total_equity, cash)
        return balance, equity


async def fetch_balance_data() -> dict | None:
    """Fetch balance + equity from DMarket API. Shared by callbacks and views.

    Returns dict with cash_str/avail_str/frozen_str/locked_str/total_str,
    or None on failure. Used by /status, STATUS button, and cb_refresh_status.
    """
    try:
        _, equity = await fetch_equity()
    except Exception as e:
        logger.warning("fetch_balance_data failed: %s", e)
        return None
    frozen = equity.get("frozen", 0)
    return {
        "cash_str": f"${equity['cash']:.2f}",
        "avail_str": f"${equity['available']:.2f}",
        "frozen_str": f"${frozen:.2f}" if frozen > 0 else "",
        "locked_str": f"${equity['assets']:.2f} ({equity['count']} items)",
        "total_str": f"${equity['total']:.2f}",
    }
