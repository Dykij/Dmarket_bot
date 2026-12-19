"""Batched ``decision_logs`` writes for the backtest process (result-preserving).

``price_db.log_decision`` commits once per row, about one commit per title per tick.
While installed, rows are kept in memory with the timestamp of the call and written
by ``flush()`` in call order, in one transaction. The engine flushes at the end of
every tick and ``uninstall()`` flushes the rest, so the table ends up the same.
Nothing in the trading cycle reads ``decision_logs``. ``src/`` is not changed.
"""

from __future__ import annotations

from typing import Any

from src.utils import clock


class DecisionLogBuffer:
    """Replaces ``log_decision`` of one PriceHistoryDB instance with a buffered version."""

    def __init__(self, db: Any) -> None:
        self._db = db
        self._rows: list[tuple[str, str, str, str, float]] = []
        self.installed = False

    def _log_decision(self, hash_name: str, decision: str, reason: str, details: str = "") -> None:
        with self._db._db_lock:
            self._rows.append((hash_name, decision, reason, details, clock.now_ts()))

    def install(self) -> None:
        if self.installed:
            return
        self._db.log_decision = self._log_decision
        self.installed = True

    def flush(self) -> None:
        with self._db._db_lock:
            if not self._rows:
                return
            with self._db.state_conn:
                self._db.state_conn.executemany(
                    "INSERT INTO decision_logs "
                    "(hash_name, decision, reason, details, timestamp) "
                    "VALUES (?, ?, ?, ?, ?)",
                    self._rows,
                )
            self._rows.clear()

    def uninstall(self) -> None:
        if not self.installed:
            return
        self._db.__dict__.pop("log_decision", None)
        self.installed = False
        self.flush()
