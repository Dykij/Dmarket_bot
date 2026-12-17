"""db_lock.py — Decorator that runs a PriceHistoryDB method under its ``_db_lock``.

A sqlite3 connection shared between threads must not be used concurrently: the trading cycle
works through ``run_in_thread``, while the daily briefing (``asyncio.to_thread``) and Telegram
commands (event loop) call the same methods directly. Locking inside the method protects every
caller. ``_db_lock`` is an RLock, so calls through ``run_in_thread`` and nested calls re-enter it.

Put it UNDER ``@with_db_retry``: a direct caller then sleeps between retries without the lock.
Rows must be fetched inside the method, never from a returned cursor.
"""

from __future__ import annotations

import functools
from collections.abc import Callable
from typing import Any, Concatenate, ParamSpec, TypeVar

P = ParamSpec("P")
R = TypeVar("R")


def with_db_lock(func: Callable[Concatenate[Any, P], R]) -> Callable[Concatenate[Any, P], R]:
    """Hold ``self._db_lock`` for the whole call."""

    @functools.wraps(func)
    def wrapper(self: Any, *args: P.args, **kwargs: P.kwargs) -> R:
        with self._db_lock:
            return func(self, *args, **kwargs)

    return wrapper
