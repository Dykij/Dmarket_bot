"""
core.py — PriceHistoryDB orchestrator (bifurcated SQLite, v14.9).

Splits trading state and historical analysis into two physical databases:
    dmarket_state.db   — (OLTP) Fast transactions: orders, inventory, scan state
    dmarket_history.db — (OLAP) Bulk analytical data: price observations

Composes focused mixins for each table group:
    history.py       — price_history (observations + liquidez + wash trading)
    state.py         — scanning_state (cursor, etc.)
    inventory.py     — virtual_inventory + decision_logs + missed_opportunities
    targets.py       — active_targets (placed buy orders)
    asset_status.py  — asset_status (v12.2 trade_protected, reverted)
    low_fee.py       — low_fee_cache (v12.0 daily refresh)
    pump_blacklist.py — pump_blacklist (v12.7 FOMO protection, persistent)

v14.9 Improvements:
- Performance PRAGMAs (cache_size, temp_store, mmap_size, synchronous)
- Periodic PRAGMA optimize
"""

from __future__ import annotations

import asyncio
import atexit
import contextlib
import logging
import os
import sqlite3
import threading
from collections.abc import Callable
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from src.db.db_lock import with_db_lock
from src.db.price_history.schema import (
    _SchemaMixin,
)
from src.db.backup import default_backup_dir, has_fresh, snapshot
from src.db.sqlite_helpers import apply_sqlite_pragmas
from src.utils.data_dir import get_data_dir

from .analytics_logs import _AnalyticsLogsMixin
from .buy_intents import _BuyIntentsMixin
from .asset_status import _AssetStatusMixin
from .history import _HistoryMixin
from .inventory import _InventoryMixin
from .low_fee import _LowFeeMixin
from .pump_blacklist import _PumpBlacklistMixin
from .state import _StateMixin
from .targets import _TargetsMixin

logger = logging.getLogger("PriceHistoryDB")

# Thread pool for async SQLite operations — bounded to prevent thread explosion
# v15.1: Increased from 2 to 4 workers for better concurrency
_db_executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="sqlite")


class PriceHistoryDB(_SchemaMixin, _HistoryMixin,
    _BuyIntentsMixin,
    _StateMixin,
    _InventoryMixin,
    _AnalyticsLogsMixin,
    _TargetsMixin,
    _AssetStatusMixin,
    _LowFeeMixin,
    _PumpBlacklistMixin,
):
    """Bifurcated SQLite-backed price history with trend analysis."""

    def __init__(
        self,
        state_db: str = "dmarket_state.db",
        history_db: str = "dmarket_history.db",
    ) -> None:
        self._closed = False
        # v12.8: Resolve data_dir from project ROOT, not from src/.
        # File path: src/db/price_history/core.py → 4 .parent levels
        # to reach the project root. (Previous: 3 .parent levels = src/,
        # which silently wrote to src/data/ — now fixed.)
        self.data_dir = get_data_dir()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.state_path = self.data_dir / state_db
        self.history_path = self.data_dir / history_db

        # Initialize Connections
        self.state_conn = self._open(self.state_path)
        self.history_conn = self._open(self.history_path)

        # Thread safety: one lock per connection to prevent concurrent
        # access from the ThreadPoolExecutor workers (SQLite connections
        # are NOT thread-safe even with WAL mode).
        self._state_lock = threading.Lock()
        self._history_lock = threading.Lock()
        # Combined lock for run_in_thread — serializes all DB ops
        # to prevent "database is locked" errors
        self._db_lock = threading.RLock()

        # v14.1: Hardened file permissions — restrict to owner only
        try:
            os.chmod(str(self.state_path), 0o600)
            os.chmod(str(self.history_path), 0o600)
        except OSError:
            pass

        self._init_schemas()

        # Ensure connections are closed on process exit
        atexit.register(self.close)

    @staticmethod
    def _open(path: Path) -> sqlite3.Connection:
        """Open one DB with WAL and busy_timeout, then check it is not damaged.

        quick_check reads every page (about 2.4 s on a 1.85M-row history DB, measured). A damaged
        file stops the start; it is never repaired or overwritten here.
        """
        try:
            conn = sqlite3.connect(str(path), check_same_thread=False)
        except sqlite3.OperationalError as e:
            raise RuntimeError(
                f"База {path} не открылась: {e}. Проверьте права и место в папке {path.parent}; "
                "или задайте DMARKET_DATA_DIR в окружении до запуска (export). База не изменена."
            ) from e
        conn.row_factory = sqlite3.Row
        try:
            # v12.7: WAL lets readers and one writer run together (fewer "database is locked").
            apply_sqlite_pragmas(conn)
        except sqlite3.OperationalError as e:
            conn.close()
            raise RuntimeError(
                f"База {path} не открылась для записи: {e}. Проверьте права и место на диске "
                f"в папке {path.parent}; или задайте DMARKET_DATA_DIR в окружении до запуска (export). База не изменена."
            ) from e
        result = conn.execute("PRAGMA quick_check").fetchone()[0]
        if result != "ok":
            conn.close()
            raise sqlite3.DatabaseError(
                f"База {path} повреждена ({result}). Бот не стартует и файл не изменён. "
                f"Восстановите из копии в {path.parent / 'backups'} (backup.restore)."
            )
        return conn

    @with_db_lock
    def optimize(self) -> None:
        """v14.9: Periodic PRAGMA optimize for query planner statistics.
        
        Call this periodically (e.g., every 1000 cycles) to keep
        the query planner statistics up to date.
        """
        with contextlib.suppress(Exception):
            # Sample each index instead of scanning it: a full ANALYZE of 1.85M rows held
            # _db_lock for 1.6 s, and the event loop waits for that lock.
            self.state_conn.execute("PRAGMA analysis_limit = 1000")
            self.history_conn.execute("PRAGMA analysis_limit = 1000")
            self.state_conn.execute("PRAGMA optimize")
            self.history_conn.execute("PRAGMA optimize")
            # v15.1: ANALYZE updates query planner statistics for better index usage
            self.state_conn.execute("ANALYZE")
            self.history_conn.execute("ANALYZE")
            logger.debug("[v14.9] SQLite PRAGMA optimize + ANALYZE completed")

    @with_db_lock
    def wal_checkpoint(self) -> None:
        """Periodic WAL checkpoint to prevent unbounded WAL file growth.
        
        Call every ~1000 cycles (or every few hours) during 24/7 operation.
        TRUNCATE mode checkpoints and truncates the WAL file.
        """
        with contextlib.suppress(Exception):
            self.state_conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            self.history_conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            logger.debug("[WAL] Checkpoint completed")

    async def run_in_thread(self, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        """Run a synchronous DB operation in the thread pool to avoid
        blocking the async event loop.

        Uses a threading.Lock to serialize access to SQLite connections
        (they are NOT thread-safe even with WAL mode).

        Usage in async code:
            row = await price_db.run_in_thread(
                price_db.state_conn.execute, "SELECT ...", (param,)
            )
            rows = await price_db.run_in_thread(row.fetchall)
        """
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(
            _db_executor, lambda: self._run_locked(fn, *args, **kwargs)
        )

    def _run_locked(self, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        """Execute fn with the DB lock held."""
        with self._db_lock:
            return fn(*args, **kwargs)


    @with_db_lock
    def execute_and_fetchone(self, query: str, params: tuple = ()) -> sqlite3.Row | None:
        """Executes a query and fetches one row synchronously.
        Designed to be passed to run_in_thread to avoid cross-thread cursor passing.
        """
        cursor = self.state_conn.cursor()
        try:
            return cursor.execute(query, params).fetchone()
        finally:
            cursor.close()

    @with_db_lock
    def execute_and_get_lastrowid(self, query: str, params: tuple = ()) -> int:
        """Executes an INSERT query and returns the lastrowid synchronously.
        Designed to be passed to run_in_thread to avoid cross-thread cursor passing.
        """
        with self.state_conn:
            cursor = self.state_conn.cursor()
            try:
                cursor.execute(query, params)
                return cursor.lastrowid
            finally:
                cursor.close()

    def backup(self, dest_dir: Any = None, state_keep: int = 3, history_keep: int = 3,
               trading_keep: int = 7, min_age_hours: float = 20.0) -> list[Path]:
        """Verified daily copies of the trading, state and history DBs; returns the new files.

        A DB whose daily copy is younger than ``min_age_hours`` is skipped (the scheduler calls
        this every 8 hours). The small trading DB goes first and a failure of one DB does not
        stop the others: all failures are raised together at the end. Copies are read through
        their own connections, so ``_db_lock`` is not held.
        """
        dest = Path(dest_dir) if dest_dir else default_backup_dir()
        paths: list[Path] = []
        errors: list[str] = []
        for src, keep in (
            (self.data_dir / "dmarket_trading.db", trading_keep),
            (self.state_path, state_keep),
            (self.history_path, history_keep),
        ):
            if not src.exists() or has_fresh(dest, src.stem, "daily", min_age_hours):
                continue
            try:
                paths.append(snapshot(src, dest, "daily", keep=keep))
            except (OSError, sqlite3.Error) as e:
                errors.append(f"{src.name}: {e}")
        if errors:
            raise OSError("копия не сделана: " + "; ".join(errors))
        return paths

    def close(self) -> None:
        """Checkpoint and close both connections. Safe to call more than once."""
        if getattr(self, "_closed", False):
            return
        self._closed = True
        atexit.unregister(self.close)
        for conn in (self.state_conn, self.history_conn):
            with contextlib.suppress(Exception):
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            with contextlib.suppress(Exception):
                conn.close()
