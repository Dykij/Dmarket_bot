"""When the last trading cycle worked, and why the later ones did not."""

from __future__ import annotations

import time

# An empty answer stretches the pause between cycles to 5 minutes (_compute_scan_delay)
STALE_AFTER_S = 600.0


class CycleWatch:
    """A cycle that fails is retried forever and one that hangs never ends: the task is alive in both cases."""

    def __init__(self) -> None:
        self._last_good = time.monotonic()  # the start counts: the first cycle gets its time too
        self._seen_good = False
        self._running = False
        self._problem: str | None = None

    def begin(self) -> None:
        self._running = True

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
        if self._problem is not None:
            return self._problem
        return "проход завис или идёт слишком долго" if self._running else "новый проход не начинается"

    def describe(self) -> str:
        """One line for /status."""
        minutes = int(self.idle_s // 60)
        if self.is_stale:
            return f"не работает {minutes} мин: {self.problem}"
        if not self._seen_good:
            return "первый проход ещё не закончен"
        return "меньше минуты назад" if minutes == 0 else f"{minutes} мин назад"
