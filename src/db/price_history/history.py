"""
history.py — Price history (price_history) reads + writes + analytics.

Mixin with the OLAP-side methods: observation writes, recent-price queries,
liquidity metrics, trimmed mean, and wash-trading detection.
Mixed into `PriceHistoryDB` (see `core.py`).

v12.7: write methods wrapped with @with_db_retry.
"""

from __future__ import annotations

import contextlib

import logging
from typing import Any

from src.db.db_lock import with_db_lock
from src.db.db_retry import with_db_retry
from src.utils import clock

logger = logging.getLogger("PriceHistoryDB")


class _HistoryMixin:
    """Read + write for the price_history table and its analytics."""

    # These attributes are set on the instance by PriceHistoryDB.__init__
    history_conn: Any

    @with_db_retry(operation_name="record_prices_batch")
    @with_db_lock
    def record_prices_batch(self, prices: list[tuple[str, float, str]]) -> int:
        """Batch-insert price observations into ``price_history``.

        Called by ``CycleOrchestrator._maybe_record_price_history`` when
        ``Config.PRICE_HISTORY_RECORDING_ENABLED`` is True (disabled by default).
        """
        now = clock.now_ts()
        rows = [(h, p, s, now) for h, p, s in prices if p > 0]
        if not rows:
            return 0
        with self.history_conn:
            self.history_conn.executemany(
                "INSERT INTO price_history (hash_name, price, source, recorded_at) "
                "VALUES (?, ?, ?, ?)",
                rows,
            )
        return len(rows)

    def _history_lock_ctx(self) -> Any:
        db_lock = getattr(self, "_db_lock", None)
        return db_lock if db_lock is not None else contextlib.nullcontext()

    def get_recent_prices(self, hash_name: str, days: int = 7) -> list[tuple[float, float]]:
        """(price in USD, Unix time) pairs, NEWEST FIRST: reverse them for EWMA and other time series.

        These are best asks recorded by the bot, not sales.
        """
        cutoff = clock.now_ts() - (days * 86400)
        with self._history_lock_ctx():
            rows = self.history_conn.execute(
                "SELECT price, recorded_at FROM price_history "
                "WHERE hash_name = ? AND recorded_at > ? ORDER BY recorded_at DESC",
                (hash_name, cutoff),
            ).fetchall()
        return [(r["price"], r["recorded_at"]) for r in rows]

    def is_crashing(self, hash_name: str, consecutive_drops: int = 3) -> bool:
        prices = self.get_recent_prices(hash_name, days=14)
        if len(prices) < consecutive_drops + 1:
            return False
        return all(prices[i][0] < prices[i + 1][0] for i in range(consecutive_drops))

    # ------------------------------------------------------------------
    # v12.2 Phase 2.4: Multi-level liquidity verification
    # ------------------------------------------------------------------
    def get_liquidity_metrics(self, hash_name: str, days: int = 23) -> dict[str, Any]:
        """
        Calculate liquidity metrics for an asset based on historical price observations.
        Mirrors the Gemini-recommended multi-level filter:
        - ALL_SALES (total historical observations)
        - DAYS_COUNT (lookback window in days)
        - SALE_COUNT (sales in window)
        - FIRST_SALE (oldest sale in window, in days)
        - LAST_SALE (most recent sale age, in days)

        Returns dict with metrics and an is_liquid flag computed from Config thresholds.
        """
        prices = self.get_recent_prices(hash_name, days=days)
        now = clock.now_ts()

        if not prices:
            return {
                "total_sales": 0,
                "sales_in_window": 0,
                "first_sale_age_days": None,
                "last_sale_age_days": None,
                "is_liquid": False,
                "reason": "no_data",
            }

        timestamps = [t for _, t in prices]
        oldest_ts = min(timestamps)
        newest_ts = max(timestamps)

        first_sale_age_days = (now - oldest_ts) / 86400.0
        last_sale_age_days = (now - newest_ts) / 86400.0

        metrics: dict[str, Any] = {
            "total_sales": len(prices),
            "sales_in_window": len(prices),
            "first_sale_age_days": first_sale_age_days,
            "last_sale_age_days": last_sale_age_days,
            "is_liquid": True,
            "reason": "ok",
        }

        # Apply thresholds from config
        from src.config import Config

        if metrics["total_sales"] < Config.MIN_TOTAL_SALES:
            metrics["is_liquid"] = False
            metrics["reason"] = (
                f"insufficient_total_sales({metrics['total_sales']}<{Config.MIN_TOTAL_SALES})"
            )
        elif metrics["sales_in_window"] < Config.MIN_SALES_IN_WINDOW:
            metrics["is_liquid"] = False
            metrics["reason"] = (
                f"insufficient_window_sales"
                f"({metrics['sales_in_window']}<{Config.MIN_SALES_IN_WINDOW})"
            )
        elif metrics["first_sale_age_days"] > Config.MAX_FIRST_SALE_AGE_DAYS:
            metrics["is_liquid"] = False
            metrics["reason"] = (
                f"first_sale_too_old"
                f"({metrics['first_sale_age_days']:.1f}d>{Config.MAX_FIRST_SALE_AGE_DAYS}d)"
            )
        elif metrics["last_sale_age_days"] > Config.MAX_LAST_SALE_AGE_DAYS:
            metrics["is_liquid"] = False
            metrics["reason"] = (
                f"last_sale_too_old"
                f"({metrics['last_sale_age_days']:.1f}d>{Config.MAX_LAST_SALE_AGE_DAYS}d)"
            )

        return metrics

    def get_avg_price(self, hash_name: str, days: int = 7) -> float | None:
        cutoff = clock.now_ts() - (days * 86400)
        with self._history_lock_ctx():
            row = self.history_conn.execute(
                "SELECT AVG(price) as avg_price FROM price_history "
                "WHERE hash_name = ? AND recorded_at > ?",
                (hash_name, cutoff),
            ).fetchone()
        return row["avg_price"] if row and row["avg_price"] else None

    # ------------------------------------------------------------------
    # v12.2 Phase 2.3: Trimmed Mean (resistant to wash trading)
    # ------------------------------------------------------------------
    def get_trimmed_mean(
        self,
        hash_name: str,
        days: int = 14,
        boost_pct: float = 24.0,
        max_outliers: int = 3,
    ) -> float | None:
        """
        Compute the trimmed mean of historical prices.

        Algorithm:
        1. Get all prices within the time window
        2. Compute the arithmetic mean
        3. Iteratively remove up to `max_outliers` points that exceed the mean
           by `boost_pct`% (in either direction)
        4. Recompute the mean on the cleaned set

        Returns None if no data available.

        Example:
            prices = [10, 10, 10, 100, 10, 10]
            raw_mean = 25
            100 is +300% from mean → outlier, remove
            cleaned = [10, 10, 10, 10, 10]
            trimmed_mean = 10
        """
        prices_with_time = self.get_recent_prices(hash_name, days=days)
        if not prices_with_time:
            return None

        prices = [p for p, _ in prices_with_time]
        if not prices:
            return None

        current_prices = list(prices)
        for _ in range(max_outliers):
            if len(current_prices) < 3:
                break
            mean = sum(current_prices) / len(current_prices)
            if mean <= 0:
                break
            upper = mean * (1.0 + boost_pct / 100.0)
            lower = mean * (1.0 - boost_pct / 100.0)
            # Find the most extreme outlier
            worst_idx = -1
            worst_dev = 0.0
            for i, p in enumerate(current_prices):
                if p > upper:
                    dev = (p - mean) / mean
                    if dev > worst_dev:
                        worst_dev = dev
                        worst_idx = i
                elif p < lower:
                    dev = (mean - p) / mean
                    if dev > worst_dev:
                        worst_dev = dev
                        worst_idx = i
            if worst_idx < 0:
                break  # No more outliers
            current_prices.pop(worst_idx)

        if not current_prices:
            return None
        return sum(current_prices) / len(current_prices)

    def detect_wash_trading(
        self,
        hash_name: str,
        days: int = 14,
        boost_pct: float = 24.0,
        max_outliers: int = 3,
        divergence_pct: float = 50.0,
    ) -> bool:
        """
        Returns True if the asset looks LEGITIMATE (not wash-traded).
        Returns False if raw mean is X% higher than trimmed mean,
        indicating anomalous trades inflating the price.

        divergence_pct=50.0 means raw mean is 50% higher than trimmed → flagged.
        """
        trimmed = self.get_trimmed_mean(
            hash_name, days=days, boost_pct=boost_pct, max_outliers=max_outliers
        )
        raw = self.get_avg_price(hash_name, days=days)
        if trimmed is None or raw is None:
            return True  # No data, don't flag
        if trimmed <= 0:
            return True
        # If raw mean is much higher than trimmed mean, wash trading suspected
        divergence = ((raw - trimmed) / trimmed) * 100.0
        return divergence < divergence_pct

    # ------------------------------------------------------------------
    # v14.1 Trade History (CVD / VPIN / VWAP accumulation)
    # ------------------------------------------------------------------
    @with_db_retry(operation_name="save_trades_batch")
    @with_db_lock
    def save_trades_batch(
        self, hash_name: str, trades: list[dict[str, Any]],
    ) -> int:
        """Bulk-insert trade records into trade_history. Returns count inserted.
        
        v15.2: Uses executemany for ~10x speedup on batch inserts.
        """
        now = clock.now_ts()
        rows = [
            (
                hash_name,
                t["price"],
                str(t.get("date")) if t.get("date") else None,
                now,
                t.get("side") if t.get("side") in (1, -1) else None,
            )
            for t in trades
            if t.get("price", 0) > 0
        ]
        if not rows:
            return 0
        if not getattr(self, "_trade_unique_ok", True):
            # No unique index (duplicates were found at start-up): insert only rows that are
            # not there yet. The side of an existing row is not filled in this path.
            with self.history_conn:
                self.history_conn.executemany(
                    "INSERT INTO trade_history (hash_name, price, trade_date, recorded_at, side) "
                    "SELECT ?, ?, ?, ?, ? WHERE NOT EXISTS ("
                    "SELECT 1 FROM trade_history WHERE hash_name = ? AND price = ? "
                    "AND trade_date IS ?)",
                    [(n, p, d, ts, sd, n, p, d) for (n, p, d, ts, sd) in rows],
                )
            return len(rows)
        with self.history_conn:
            self.history_conn.executemany(
                "INSERT INTO trade_history "
                "(hash_name, price, trade_date, recorded_at, side) "
                "VALUES (?, ?, ?, ?, ?) "
                # same sale seen again (idx_trade_unique): keep the row, fill a side saved as NULL
                "ON CONFLICT(hash_name, price, trade_date) DO UPDATE SET "
                "side = COALESCE(trade_history.side, excluded.side)",
                rows,
            )
        return len(rows)

    def get_trade_history(
        self, hash_name: str, days: int = 30, limit: int = 200,
    ) -> list[dict[str, Any]]:
        """Read the most recent `limit` trades within `days`, oldest first.

        Audit 2026-12-13: time is the trade's own unix timestamp (`trade_date`, last-sales
        `date`) when it is numeric, else the insert time; the old query returned the OLDEST
        `limit` rows by insert time, so CVD/VPIN/VWAP ran on a stale window.
        """
        cutoff = clock.now_ts() - (days * 86400)
        with self._history_lock_ctx():
            rows = self.history_conn.execute(
                "SELECT price, side, ts FROM ("
                "  SELECT id, price, side, "
                "    CASE WHEN trade_date GLOB '[0-9]*' AND trade_date NOT GLOB '*[^0-9.]*' "
                "         THEN CAST(trade_date AS REAL) ELSE recorded_at END AS ts "
                "  FROM trade_history WHERE hash_name = ?"
                ") WHERE ts > ? ORDER BY ts DESC, id DESC LIMIT ?",
                (hash_name, cutoff, limit),
            ).fetchall()
        # compatible with the microstructure API: price, timestamp (seconds), side (+1/-1/None)
        return [
            {"price": r["price"], "timestamp": r["ts"], "side": r["side"]}
            for r in reversed(rows)
        ]

    @with_db_retry(operation_name="cleanup_old_trades")  # P1-5: retry on transient lock
    @with_db_lock
    def cleanup_old_trades(self, days: int = 90, max_rows: int = -1) -> int:
        """Prune trade_history records older than N days, at most ``max_rows`` (-1 = all).

        Returns count deleted.
        """
        cutoff = clock.now_ts() - (days * 86400)
        with self.history_conn:  # P1-5: use context manager for auto-rollback
            cursor = self.history_conn.execute(
                "DELETE FROM trade_history WHERE id IN "
                "(SELECT id FROM trade_history WHERE recorded_at < ? LIMIT ?)",
                (cutoff, max_rows),
            )
            return cursor.rowcount

    @with_db_retry(operation_name="cleanup_old_prices")  # P1-5: retry on transient lock
    @with_db_lock
    def cleanup_old_prices(self, days: int = 30, max_rows: int = -1) -> int:
        """Prune price_history records older than N days, at most ``max_rows`` (-1 = all).

        Returns count deleted. ``_db_lock`` is held for the whole call, so a running bot must
        pass ``max_rows`` and repeat: deleting 1.85M rows at once held the lock for 34 s.

        For 24/7 operation: prevents unbounded table growth.
        ~30s cycles × multiple oracles = ~50k rows/day → 30 days = ~1.5M rows.
        """
        cutoff = clock.now_ts() - (days * 86400)
        with self.history_conn:  # P1-5: use context manager for auto-rollback
            cursor = self.history_conn.execute(
                "DELETE FROM price_history WHERE id IN "
                "(SELECT id FROM price_history WHERE recorded_at < ? LIMIT ?)",
                (cutoff, max_rows),
            )
            deleted = cursor.rowcount
        if deleted > 0 and max_rows < 0:
            logger.info(f"[DB] Cleaned up {deleted} old price_history records (>{days}d)")
        return deleted
