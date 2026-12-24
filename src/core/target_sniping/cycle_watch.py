"""When the last trading cycle worked, and why the later ones did not."""

from __future__ import annotations

import time

from tenacity import RetryError

from src.api.dmarket_api_client.backoff import CircuitOpenError

# An empty answer stretches the pause between cycles to 5 minutes (_compute_scan_delay)
STALE_AFTER_S = 600.0


class ConnectionProblem:
    """Names a failed request to DMarket for the owner."""

    def __init__(self) -> None:
        self._refused: int | None = None  # 401 or 403

    def name(self, error: BaseException) -> str:
        if isinstance(error, RetryError):  # hides the error of the last attempt
            error = error.last_attempt.exception() or error
        status = getattr(error, "status", None)
        # After a few refusals the client stops asking for a while and only says "circuit open"
        if not isinstance(error, CircuitOpenError):
            self._refused = status if status in (401, 403) else None
        if self._refused is not None:
            return f"DMarket отказал в доступе (HTTP {self._refused}), проверьте ключи API"
        return f"сбой связи с DMarket ({f'HTTP {status}' if status else type(error).__name__})"


class CycleWatch:
    """A cycle that fails is retried forever and one that hangs never ends: the task is alive in both cases."""

    def __init__(self) -> None:
        self._last_good = time.monotonic()  # the start counts: the first cycle gets its time too
        self._seen_good = False
        self._running = False
        self._begun = self._last_good
        self._problem: str | None = None

    def begin(self) -> None:
        self._running = True
        self._begun = time.monotonic()

    def end(self, problem: str | None) -> None:
        self._running = False
        self._problem = problem
        if problem is None:
            self._last_good = time.monotonic()
            self._seen_good = True

    @property
    def idle_s(self) -> float:
        """Seconds since the last cycle that worked (or since the start)."""
        return time.monotonic() - self._last_good

    @property
    def is_stale(self) -> bool:
        return self.idle_s >= STALE_AFTER_S

    @property
    def problem(self) -> str:
        # First: a cycle that hangs now matters more than why the one before it failed
        if self._running and time.monotonic() - self._begun >= STALE_AFTER_S:
            return "проход завис или идёт слишком долго"
        if self._problem is not None:
            return self._problem
        return "проход завис или идёт слишком долго" if self._running else "новый проход не начинается"

    def describe(self) -> str:
        """One line for /status."""
        minutes = int(self.idle_s // 60)
        if self.is_stale:
            return f"не работает {minutes} мин: {self.problem}"
        if not self._seen_good:
            return f"ещё не было: {self._problem}" if self._problem else "первый проход ещё не закончен"
        ago = "меньше минуты назад" if minutes == 0 else f"{minutes} мин назад"
        return f"{ago}, потом {self._problem}" if self._problem else ago
