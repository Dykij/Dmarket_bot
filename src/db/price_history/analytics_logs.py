"""
analytics_logs.py — Decision logs, equity snapshots, risk events.

v15.1: Extracted from inventory.py for single-responsibility.
Mixin for PriceHistoryDB — provides analytics logging methods.
"""

from __future__ import annotations

import logging
from typing import Any

from src.db.db_lock import with_db_lock
from src.db.db_retry import with_db_retry
from src.utils import clock

logger = logging.getLogger("PriceHistoryDB")


class _AnalyticsLogsMixin:
    """Decision logs, equity snapshots, and risk event recording."""

    # Type stub — state_conn is provided by PriceHistoryDB.__init__
    state_conn: Any

    @with_db_retry(operation_name="record_missed_opportunity")
    @with_db_lock
    def record_missed_opportunity(
        self, hash_name: str, price: float, expected_sell: float, reason: str
    ) -> None:
        """Records items we skipped but might have been profitable."""
        with self.state_conn:
            self.state_conn.execute(
                "INSERT INTO missed_opportunities "
                "(hash_name, price, expected_sell, reason, timestamp) "
                "VALUES (?, ?, ?, ?, ?)",
                (hash_name, price, expected_sell, reason, clock.now_ts()),
            )

    @with_db_retry(operation_name="log_decision")
    @with_db_lock
    def log_decision(
        self, hash_name: str, decision: str, reason: str, details: str = ""
    ) -> None:
        """Self-Reflection log — why the bot did what it did."""
        with self.state_conn:
            self.state_conn.execute(
                "INSERT INTO decision_logs "
                "(hash_name, decision, reason, details, timestamp) "
                "VALUES (?, ?, ?, ?, ?)",
                (hash_name, decision, reason, details, clock.now_ts()),
            )

    @with_db_retry(operation_name="record_equity_snapshot")
    @with_db_lock
    def record_equity_snapshot(
        self,
        cash: float,
        assets: float,
        total: float,
        realized_pnl: float,
        note: str = "",
    ) -> int:
        """Record equity snapshot (deduplicated per UTC day). Returns row id."""
        today = clock.now_utc().strftime("%Y-%m-%d")
        ts = clock.now_ts()
        with self.state_conn:
            existing = self.state_conn.execute(
                "SELECT id FROM equity_snapshots WHERE snapshot_date = ?", (today,)
            ).fetchone()
            if existing:
                self.state_conn.execute(
                    """UPDATE equity_snapshots
                       SET taken_at = ?, cash = ?, assets = ?, total = ?,
                           realized_pnl = ?, note = ?
                       WHERE id = ?""",
                    (ts, cash, assets, total, realized_pnl, note, existing["id"]),
                )
                return int(existing["id"])
            cur = self.state_conn.execute(
                """INSERT INTO equity_snapshots
                   (taken_at, snapshot_date, cash, assets, total, realized_pnl, note)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (ts, today, cash, assets, total, realized_pnl, note),
            )
            return int(cur.lastrowid)

    @with_db_lock
    def get_equity_snapshots(self, days: int = 30) -> list[dict]:
        """Get last N days of equity snapshots (oldest first)."""
        cutoff = clock.now_ts() - days * 86400
        rows = self.state_conn.execute(
            "SELECT id, snapshot_date, cash, assets, total, realized_pnl, note, taken_at FROM equity_snapshots WHERE taken_at > ? ORDER BY taken_at ASC",
            (cutoff,),
        ).fetchall()
        return [
            {
                "date": r["snapshot_date"],
                "cash": r["cash"],
                "assets": r["assets"],
                "total": r["total"],
                "realized_pnl": r["realized_pnl"],
                "note": r["note"] or "",
                "taken_at": r["taken_at"],
            }
            for r in rows
        ]

    @with_db_retry(operation_name="record_risk_event")
    @with_db_lock
    def record_risk_event(
        self, event_type: str, severity: str = "warning", details: str = ""
    ) -> int:
        """Record risk event for audit trail + daily briefing."""
        with self.state_conn:
            cur = self.state_conn.execute(
                "INSERT INTO risk_events (ts, event_type, severity, details) VALUES (?, ?, ?, ?)",
                (clock.now_ts(), event_type, severity, details[:1000]),
            )
            return int(cur.lastrowid)

    @with_db_lock
    def get_risk_events_today(self, days_ago: int = 0) -> list[dict]:
        """Risk events of the current UTC day, or of the day `days_ago` days before it."""
        midnight = clock.now_ts() - (clock.now_ts() % 86400) - days_ago * 86400
        rows = self.state_conn.execute(
            "SELECT id, ts, event_type, severity, details FROM risk_events "
            "WHERE ts >= ? AND ts < ? ORDER BY ts DESC",
            (midnight, midnight + 86400),
        ).fetchall()
        return [
            {"ts": r["ts"], "type": r["event_type"], "severity": r["severity"], "details": r["details"]}
            for r in rows
        ]
