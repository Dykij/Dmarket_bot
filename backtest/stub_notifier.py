"""Telegram notifier that only counts calls during a backtest."""

from __future__ import annotations

import logging
from typing import Any

from backtest.sleep_tracker import (  # noqa: F401
    SleepLoopGuardError,
    SleepTracker,
)

logger = logging.getLogger("BacktestEngine")


class StubNotifier:
    """In-memory Telegram notifier stub that counts calls without network."""

    def __init__(self) -> None:
        self.calls: int = 0
        self.events: list[str] = []

    async def _hit(self, name: str) -> bool:
        self.calls += 1
        self.events.append(name)
        return False

    async def buy(self, *args: Any, **kwargs: Any) -> bool:
        return await self._hit("buy")

    async def listed(self, *args: Any, **kwargs: Any) -> bool:
        return await self._hit("listed")

    async def sell(self, *args: Any, **kwargs: Any) -> bool:
        return await self._hit("sell")

    async def equity_milestone(self, *args: Any, **kwargs: Any) -> bool:
        return await self._hit("equity_milestone")

    async def error(self, *args: Any, **kwargs: Any) -> bool:
        return await self._hit("error")

    async def crash(self, *args: Any, **kwargs: Any) -> bool:
        return await self._hit("crash")

    async def circuit_open(self, *args: Any, **kwargs: Any) -> bool:
        return await self._hit("circuit_open")

    async def daily_briefing(self, *args: Any, **kwargs: Any) -> bool:
        return await self._hit("daily_briefing")

    async def custom(self, *args: Any, **kwargs: Any) -> bool:
        return await self._hit("custom")
