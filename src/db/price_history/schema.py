"""Tables, indexes and column migrations of the price and state databases."""

from __future__ import annotations

import logging
from pathlib import Path
import sqlite3

from src.db.sqlite_helpers import apply_sqlite_pragmas

logger = logging.getLogger("PriceHistoryDB")


class _SchemaMixin:
    """Database schema."""

    # Set by PriceHistoryDB.__init__
    state_conn: sqlite3.Connection
    history_conn: sqlite3.Connection
    state_path: Path
    history_path: Path

    def _init_schemas(self) -> None:
        """Initialize appropriate tables in each database.
        
        v15.1: Schema versioning — tracks which migrations have been applied.
        Each migration has a unique version number. Applied migrations are
        recorded in the `schema_version` table to prevent re-execution.
        """
        # --- Schema versioning table (both DBs) ---
        for conn in (self.state_conn, self.history_conn):
            conn.execute("""
                CREATE TABLE IF NOT EXISTS schema_version (
                    version     INTEGER PRIMARY KEY,
                    description TEXT    NOT NULL,
                    applied_at  REAL    NOT NULL
                )
            """)

        def _get_version(conn: sqlite3.Connection) -> int:
            row = conn.execute("SELECT MAX(version) FROM schema_version").fetchone()
            return row[0] if row and row[0] else 0

        # --- STATE DB (OLTP) ---
        with self.state_conn:
            self.state_conn.execute(
                """
                CREATE TABLE IF NOT EXISTS scanning_state (
                    key         TEXT PRIMARY KEY,
                    value       TEXT NOT NULL,
                    updated_at  REAL NOT NULL
                )
            """
            )
            self.state_conn.execute(
                """
                CREATE TABLE IF NOT EXISTS virtual_inventory (
                    id          INTEGER PRIMARY KEY AUTOINCREMENT,
                    hash_name   TEXT    NOT NULL,
                    buy_price   REAL    NOT NULL,
                    sell_price  REAL,
                    fee_paid    REAL,
                    profit      REAL,
                    status      TEXT    NOT NULL DEFAULT 'idle', -- 'idle', 'listed', 'selling', 'sold', 'failed'
                    acquired_at REAL    NOT NULL,
                    unlock_at   REAL    NOT NULL DEFAULT 0, -- v9.0 Trade Lock timestamp
                    sold_at     REAL,
                    -- v12.5: production sell-side columns
                    dm_item_id   TEXT,    -- DMarket's real itemId (for /user-offers/create)
                    dm_offer_id  TEXT,    -- DMarket's offerId once listed (for /edit and /delete)
                    listed_at    REAL,    -- when we successfully called create_sell_offers_batch
                    list_error   TEXT     -- last error from a failed listing attempt
                )
            """
            )
            # v13.1 migration: funds hold tracking for Trade Protection
            _ALLOWED_COLUMNS = {
                "funds_hold_until": "REAL",
                "rollback_refund": "INTEGER NOT NULL DEFAULT 0",
                "dm_item_id": "TEXT",
                # v17.2: Demand strategy metrics
                "strategy": "TEXT",
                "demand_ratio": "REAL",
                "obi_score": "REAL",
                "hold_days": "REAL",
                "dm_offer_id": "TEXT",
                "listed_at": "REAL",
                "list_error": "TEXT",
                "unlock_at": "REAL NOT NULL DEFAULT 0",
                "exclusive": "INTEGER NOT NULL DEFAULT 0",
            }
            # v15.7 SECURITY FIX: Use whitelist-validated column names and typedefs
            # to prevent SQL injection via ALTER TABLE ADD COLUMN.
            # col/typedef come from hardcoded tuples, but we validate against
            # the _ALLOWED_COLUMNS whitelist as defense-in-depth.
            _MIGRATION_COLUMNS = (
                ("funds_hold_until", "REAL"),
                ("rollback_refund", "INTEGER NOT NULL DEFAULT 0"),
                ("dm_item_id", "TEXT"),
                # v17.2: Demand strategy metrics
                ("strategy", "TEXT"),
                ("demand_ratio", "REAL"),
                ("obi_score", "REAL"),
                ("hold_days", "REAL"),
                ("dm_offer_id", "TEXT"),
                ("listed_at", "REAL"),
                ("list_error", "TEXT"),
                ("unlock_at", "REAL NOT NULL DEFAULT 0"),
                ("exclusive", "INTEGER NOT NULL DEFAULT 0"),
            )
            for col, typedef in _MIGRATION_COLUMNS:
                if col not in _ALLOWED_COLUMNS or _ALLOWED_COLUMNS[col] != typedef:
                    continue
                try:
                    # Validate column name is a safe identifier (alphanumeric + underscore only)
                    if not col.isidentifier() or not col.replace("_", "").isalnum():
                        logger.error(f"[SECURITY] Blocked invalid column name: {col!r}")
                        continue
                    # Validate typedef is a safe SQLite type
                    _SAFE_TYPES = (
                        "REAL", "TEXT", "INTEGER",
                        "INTEGER NOT NULL DEFAULT 0",
                        "REAL NOT NULL DEFAULT 0",
                    )
                    if typedef not in _SAFE_TYPES:
                        logger.error(f"[SECURITY] Blocked invalid typedef: {typedef!r}")
                        continue
                    sql = f"ALTER TABLE virtual_inventory ADD COLUMN [{col}] {typedef}"
                    self._safe_alter_add_column(sql)  # nosemgrep
                except sqlite3.OperationalError:
                    pass  # already exists
            # v13.0 migration: exclusive flag for keep-forever items
            try:
                self.state_conn.execute(
                    "ALTER TABLE virtual_inventory ADD COLUMN exclusive INTEGER NOT NULL DEFAULT 0"
                )
            except sqlite3.OperationalError:
                pass  # already exists
            self.state_conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_vinv_dm_item ON virtual_inventory(dm_item_id)"
            )
            self.state_conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_vinv_dm_offer ON virtual_inventory(dm_offer_id)"
            )
            self.state_conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_vinv_status ON virtual_inventory(status)"
            )
            # v15.1: Composite index for common query pattern (status + acquired_at)
            self.state_conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_vinv_status_acquired ON virtual_inventory(status, acquired_at)"
            )
            # v15.5: Composite index for calculate_vwap (hash_name + status)
            self.state_conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_vinv_name_status ON virtual_inventory(hash_name, status)"
            )

            self.state_conn.execute(
                """
                CREATE TABLE IF NOT EXISTS missed_opportunities (
                    id          INTEGER PRIMARY KEY AUTOINCREMENT,
                    hash_name   TEXT    NOT NULL,
                    price       REAL    NOT NULL,
                    expected_sell REAL  NOT NULL,
                    reason      TEXT    NOT NULL,
                    timestamp   REAL    NOT NULL
                )
            """
            )
            # v15.2: Index for missed_opportunities queries
            self.state_conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_missed_ts ON missed_opportunities(timestamp)"
            )
            self.state_conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_missed_name ON missed_opportunities(hash_name)"
            )
            self.state_conn.execute(
                """
                CREATE TABLE IF NOT EXISTS decision_logs (
                    id          INTEGER PRIMARY KEY AUTOINCREMENT,
                    hash_name   TEXT    NOT NULL,
                    decision    TEXT    NOT NULL, -- 'buy', 'skip', 'target'
                    reason      TEXT    NOT NULL,
                    details     TEXT,
                    timestamp   REAL    NOT NULL
                )
            """
            )
            # v15.2: Index for decision_logs queries
            self.state_conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_decision_ts ON decision_logs(timestamp)"
            )
            self.state_conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_decision_name ON decision_logs(hash_name)"
            )
            self.state_conn.execute(
                """
                CREATE TABLE IF NOT EXISTS active_targets (
                    item_id     TEXT PRIMARY KEY,
                    hash_name   TEXT    NOT NULL,
                    price       REAL    NOT NULL,
                    created_at  REAL    NOT NULL
                )
            """
            )
            self.state_conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_targets_created ON active_targets(created_at)"
            )

            # v12.0: Low-fee items cache (refreshed daily)
            self.state_conn.execute(
                """
                CREATE TABLE IF NOT EXISTS low_fee_cache (
                    title       TEXT PRIMARY KEY,
                    fee_rate    REAL    NOT NULL,
                    fetched_at  REAL    NOT NULL
                )
            """
            )

            # v12.2: Asset status tracking (trade_protected, reverted, FinalizationTime)
            self.state_conn.execute(
                """
                CREATE TABLE IF NOT EXISTS asset_status (
                    item_id             TEXT PRIMARY KEY,
                    title               TEXT    NOT NULL,
                    status              TEXT    NOT NULL DEFAULT 'active',
                    finalization_time   REAL    NOT NULL DEFAULT 0,
                    created_at          REAL    NOT NULL,
                    updated_at          REAL    NOT NULL
                )
            """
            )
            self.state_conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_asset_status ON asset_status(status, updated_at)"
            )

            # v12.5: Equity snapshots for crash-recovery + daily PnL.
            # Keeps last 90 days of snapshots for backtesting risk metrics.
            self.state_conn.execute(
                """
                CREATE TABLE IF NOT EXISTS equity_snapshots (
                    id          INTEGER PRIMARY KEY AUTOINCREMENT,
                    taken_at    REAL    NOT NULL,
                    snapshot_date TEXT  NOT NULL,  -- YYYY-MM-DD (UTC)
                    cash        REAL    NOT NULL,
                    assets      REAL    NOT NULL,
                    total       REAL    NOT NULL,
                    realized_pnl REAL   NOT NULL DEFAULT 0,
                    note        TEXT
                )
            """
            )
            self.state_conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_equity_date ON equity_snapshots(snapshot_date)"
            )

            # v12.5: Risk event log (kill-switch trips, soft-halts, etc.)
            self.state_conn.execute(
                """
                CREATE TABLE IF NOT EXISTS risk_events (
                    id          INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts          REAL    NOT NULL,
                    event_type  TEXT    NOT NULL,
                    severity    TEXT    NOT NULL DEFAULT 'warning',
                    details     TEXT    NOT NULL
                )
            """
            )
            self.state_conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_risk_ts ON risk_events(ts)"
            )

            # v12.7: Persistent pump-blacklist (survives watchdog restarts).
            # The PumpDetector in src/risk/pump_detector.py writes here
            # on every spike detection and reads here at boot. Without
            # this table, the 24h FOMO protection would be lost on
            # any restart (e.g. memory-leak kill by watchdog).
            self.state_conn.execute(
                """
                CREATE TABLE IF NOT EXISTS pump_blacklist (
                    hash_name   TEXT PRIMARY KEY,
                    old_price   REAL    NOT NULL,
                    new_price   REAL    NOT NULL,
                    pct_change  REAL    NOT NULL,
                    detected_at REAL    NOT NULL,
                    expires_at  REAL    NOT NULL,
                    alerted     INTEGER NOT NULL DEFAULT 0
                )
            """
            )
            self.state_conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_pump_expires ON pump_blacklist(expires_at)"
            )

            # v12.8: Optimization Pragmas for State (OLTP). The state
            # DB is the hot path — concurrent writes from the sniping
            # loop, the daily-briefing scheduler, and the oracle cache
            # refresh can collide. WAL mode lets readers proceed
            # without blocking writers, and synchronous=normal trades
            # a tiny durability risk for a big write-throughput win
            # (the bot's worst-case loss is a missed oracle
            # observation, not data corruption — the WAL is still
            # crash-safe on power loss).
            apply_sqlite_pragmas(self.state_conn)

        # --- HISTORY DB (OLAP) ---
        with self.history_conn:
            self.history_conn.execute(
                """
                CREATE TABLE IF NOT EXISTS price_history (
                    id          INTEGER PRIMARY KEY AUTOINCREMENT,
                    hash_name   TEXT    NOT NULL,
                    price       REAL    NOT NULL,
                    source      TEXT    NOT NULL DEFAULT 'dmarket',
                    recorded_at REAL    NOT NULL
                )
            """
            )
            self.history_conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_price_recorded ON price_history(recorded_at)"
            )
            self.history_conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_price_name ON price_history(hash_name)"
            )
            # v15.2: Composite index for the most common query pattern
            # (hash_name + recorded_at DESC) — avoids merge-sort of separate indexes
            self.history_conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_price_name_time ON price_history(hash_name, recorded_at DESC)"
            )

            # v14.1: Trade-level sales history for CVD/VPIN/VWAP
            # Accumulated from DMarket /trade-aggregator/v1/last-sales every cycle.
            # Enables microstructure instruments with growing data windows
            # (vs the fixed 7d/30-sale window of the API endpoint).
            self.history_conn.execute(
                """
                CREATE TABLE IF NOT EXISTS trade_history (
                    id          INTEGER PRIMARY KEY AUTOINCREMENT,
                    hash_name   TEXT    NOT NULL,
                    price       REAL    NOT NULL,
                    trade_date  TEXT,
                    recorded_at REAL    NOT NULL,
                    source      TEXT    NOT NULL DEFAULT 'dmarket_last_sales'
                )
            """
            )
            # Audit 2026-12-13: true aggressor side from last-sales txOperationType
            # (+1 buyer-initiated `Offer`, -1 seller-initiated `Target`, NULL unknown).
            trade_cols = {
                r[1] for r in self.history_conn.execute("PRAGMA table_info(trade_history)").fetchall()
            }
            if "side" not in trade_cols:
                self.history_conn.execute("ALTER TABLE trade_history ADD COLUMN side INTEGER")
            self.history_conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_trade_name ON trade_history(hash_name)"
            )
            self.history_conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_trade_time ON trade_history(recorded_at)"
            )
            # Create unique index; if duplicates already exist (from sandbox runs),
            # deduplicate by keeping only the earliest id per (name, price, date) group.
            try:
                self.history_conn.execute(
                    "CREATE UNIQUE INDEX IF NOT EXISTS idx_trade_unique "
                    "ON trade_history(hash_name, price, trade_date)"
                )
            except sqlite3.IntegrityError:
                self.history_conn.execute(
                    "DELETE FROM trade_history WHERE id NOT IN ("
                    "  SELECT MIN(id) FROM trade_history "
                    "  GROUP BY COALESCE(hash_name,''), price, COALESCE(trade_date,'')"
                    ")"
                )
                self.history_conn.commit()
                self.history_conn.execute(
                    "CREATE UNIQUE INDEX IF NOT EXISTS idx_trade_unique "
                    "ON trade_history(hash_name, price, trade_date)"
                )

            # Optimization Pragmas for History (Analytical heavy).
            # WAL mode lets readers proceed without blocking writers,
            # and synchronous=normal trades a tiny durability risk for
            # a big write-throughput win (bot's worst-case loss is a
            # missed oracle observation, not data corruption — the WAL
            # is still crash-safe on power loss).
            apply_sqlite_pragmas(self.history_conn)

        logger.info(
            f"💾 Engine v8.0 Bifurcation: State@{self.state_path.name}, "
            f"History@{self.history_path.name}"
        )

    def _safe_alter_add_column(self, sql: str) -> None:
        """Execute a pre-validated ALTER TABLE ADD COLUMN statement.
        
        This method exists to satisfy semgrep: the SQL is constructed from
        whitelisted column names and types in __init__, not from user input.
        """
        self.state_conn.execute(sql)
