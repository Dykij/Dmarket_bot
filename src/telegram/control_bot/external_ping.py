"""Calls an outside monitoring address while the panel works.

A server that is off cannot write to Telegram. The outside service (healthchecks.io or similar)
expects a call every minute and tells the owner when the calls stop. Off without EXTERNAL_PING_URL.
"""

from __future__ import annotations

import asyncio
import logging
import os

import aiohttp

from .state import BotState

logger = logging.getLogger("TelegramControl.external_ping")

PING_EVERY_S = 60.0


def ping_url() -> str | None:
    """The address from the environment. It works like a password: never log it."""
    url = os.getenv("EXTERNAL_PING_URL", "").strip()
    if url and not url.startswith("https://"):
        logger.error("EXTERNAL_PING_URL must start with https://, the outside check is off")
        return None
    return url or None


def is_healthy(state: BotState) -> bool:
    """False when trading was started and does not work. Trading stopped by the owner is healthy."""
    if not state.is_running:
        return True
    if state.sniping_task is None or state.sniping_task.done():
        return False
    watch = getattr(state.sniping_loop, "cycle_watch", None)
    return watch is None or not watch.is_stale


async def ping_forever(url: str, state: BotState) -> None:
    failing = False
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as session:
        while True:
            if is_healthy(state):
                try:
                    async with session.get(url, allow_redirects=False) as resp:
                        problem = None if resp.status == 200 else f"HTTP {resp.status}"
                except Exception as e:  # the text of the error can hold the address
                    problem = type(e).__name__
                if problem and not failing:
                    logger.warning("The outside check did not take the call: %s", problem)
                failing = problem is not None
            await asyncio.sleep(PING_EVERY_S)
