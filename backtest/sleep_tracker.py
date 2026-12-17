"""Replaces asyncio.sleep during a backtest so that waits cost no real time."""

from __future__ import annotations

import asyncio
import inspect
import logging
from pathlib import Path
from typing import Any

logger = logging.getLogger("BacktestEngine")


class SleepLoopGuardError(RuntimeError):
    """Raised when asyncio.sleep is called excessively within a single tick."""


class SleepTracker:
    """Count asyncio.sleep calls/sites and optionally fast-forward sleep(x) -> sleep(0)."""

    def __init__(
        self,
        *,
        fast_sleep: bool = True,
        max_calls_per_tick: int = 20_000,
        repo_root: Path | None = None,
    ) -> None:
        self.fast_sleep = fast_sleep
        self.max_calls_per_tick = max_calls_per_tick
        self.repo_root = (repo_root or Path(__file__).resolve().parent.parent).resolve()
        self.calls_total: int = 0
        self.requested_sec_total: float = 0.0
        self.per_tick_calls: int = 0
        self.sites: dict[str, dict[str, Any]] = {}
        self._orig_sleep: Any = None
        self._installed: bool = False

    def _caller_loc(self) -> str:
        frame = inspect.currentframe()
        caller = frame.f_back.f_back if frame is not None and frame.f_back is not None else None
        if caller is None:
            return "<unknown>:0"
        filename = caller.f_code.co_filename
        lineno = caller.f_lineno
        try:
            rel = Path(filename).resolve().relative_to(self.repo_root)
            return f"{rel}:{lineno}"
        except (ValueError, OSError):
            return f"{filename}:{lineno}"

    def begin_tick(self) -> None:
        self.per_tick_calls = 0

    def install(self) -> None:
        if self._installed:
            return
        orig_sleep = asyncio.sleep
        self._orig_sleep = orig_sleep
        tracker = self

        async def _patched_sleep(delay: float, result: Any = None) -> Any:
            loc = tracker._caller_loc()
            req = float(delay)
            tracker.calls_total += 1
            tracker.requested_sec_total += req
            tracker.per_tick_calls += 1
            site = tracker.sites.get(loc)
            if site is None:
                tracker.sites[loc] = {"calls": 1, "requested_sec": req}
            else:
                site["calls"] += 1
                site["requested_sec"] += req
            if tracker.per_tick_calls > tracker.max_calls_per_tick:
                top_sites = sorted(
                    tracker.sites.items(),
                    key=lambda kv: (-int(kv[1]["calls"]), kv[0]),
                )[:10]
                sites_desc = ", ".join(f"{k} ({v['calls']})" for k, v in top_sites)
                raise SleepLoopGuardError(
                    f"Sleep loop guard triggered: {tracker.per_tick_calls} > "
                    f"{tracker.max_calls_per_tick} calls in a single tick; sites: {sites_desc}"
                )
            actual_delay = 0.0 if tracker.fast_sleep else delay
            return await orig_sleep(actual_delay, result=result)

        asyncio.sleep = _patched_sleep  # type: ignore[assignment]
        self._installed = True

    def uninstall(self) -> None:
        if self._installed and self._orig_sleep is not None:
            asyncio.sleep = self._orig_sleep  # type: ignore[assignment]
            self._installed = False

    def summary(self) -> dict[str, Any]:
        return {
            "fast_sleep": self.fast_sleep,
            "sleep_calls_total": self.calls_total,
            "sleep_requested_sec_total": round(self.requested_sec_total, 6),
            "sleep_sites": {
                loc: {
                    "calls": int(data["calls"]),
                    "requested_sec": round(float(data["requested_sec"]), 6),
                }
                for loc, data in sorted(self.sites.items())
            },
        }
