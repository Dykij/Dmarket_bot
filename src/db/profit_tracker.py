import contextlib
import functools
import logging
import sqlite3
import threading
from src.db.sqlite_helpers import apply_sqlite_pragmas
from datetime import datetime, timezone
from decimal import Decimal

from src.db.db_retry import with_db_retry
from src.utils.data_dir import get_data_dir

logger = logging.getLogger("ProfitTracker")


def _locked(func):
    """Hold the instance lock for the whole call. Callers run in asyncio.to_thread workers,
    and one sqlite3 connection must not run two multi-statement transactions at once."""
    @functools.wraps(func)
    def wrapper(self, *args, **kwargs):
        with self._lock:
            return func(self, *args, **kwargs)
    return wrapper

class ProfitTrackerDB:
    def __init__(self, db_path: str = "dmarket_trading.db"):
        self._lock = threading.RLock()
        self.db_path = get_data_dir() / db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(
            str(self.db_path), check_same_thread=False
        )
        # v12.8: WAL mode for concurrent read/write (P-3).
        apply_sqlite_pragmas(self.conn)
        self.conn.row_factory = sqlite3.Row
        self._init_db()

    def _init_db(self):
        """Initialize the SQLite schema."""
        with self.conn:
            self.conn.execute('''
                CREATE TABLE IF NOT EXISTS trades (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    item_name TEXT NOT NULL,
                    buy_price REAL NOT NULL,
                    sell_price REAL NOT NULL,
                    fee_amount REAL NOT NULL,
                    net_profit REAL NOT NULL,
                    trade_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            ''')
            self.conn.execute('''
                CREATE TABLE IF NOT EXISTS daily_pnl (
                    date DATE PRIMARY KEY,
                    total_profit REAL DEFAULT 0,
                    trades_count INTEGER DEFAULT 0
                )
            ''')
            # v18.2: Open positions table (buy without matching sell)
            self.conn.execute('''
                CREATE TABLE IF NOT EXISTS open_positions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    item_name TEXT NOT NULL,
                    buy_price REAL NOT NULL,
                    buy_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    offer_id TEXT,
                    sold INTEGER DEFAULT 0
                )
            ''')
            # v15.5: Indexes for audit/reporting queries
            self.conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_trades_date ON trades(trade_date)"
            )
            self.conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_trades_item ON trades(item_name)"
            )
            self.conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_open_positions_item ON open_positions(item_name)"
            )
            self.conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_open_positions_sold ON open_positions(sold)"
            )
        logger.info(f"Profit Tracker DB initialized at {self.db_path}")

    @with_db_retry(operation_name="profit_tracker.record_trade")
    @_locked
    def record_trade(self, item_name: str, buy_price: Decimal, sell_price: Decimal, fee_rate: Decimal):
        """Record a completed round-trip trade."""
        fee_amount = sell_price * fee_rate
        net_profit = (sell_price - fee_amount) - buy_price

        with self.conn:
            self.conn.execute('''
                INSERT INTO trades (item_name, buy_price, sell_price, fee_amount, net_profit)
                VALUES (?, ?, ?, ?, ?)
            ''', (item_name, float(buy_price), float(sell_price), float(fee_amount), float(net_profit)))

            # Upsert daily PnL
            today = datetime.now().date().isoformat()
            self.conn.execute('''
                INSERT INTO daily_pnl (date, total_profit, trades_count)
                VALUES (?, ?, 1)
                ON CONFLICT(date) DO UPDATE SET 
                    total_profit = total_profit + ?,
                    trades_count = trades_count + 1
            ''', (today, net_profit, net_profit))

        logger.info(f"✅ Trade Recorded [{item_name}]: PnL = ${net_profit:.2f}")

    @with_db_retry(operation_name="profit_tracker.record_buy")
    @_locked
    def record_buy(self, item_name: str, buy_price: float, offer_id: str = "") -> int:
        """Record a buy event. Returns the open_positions row id."""
        with self.conn:
            cursor = self.conn.execute('''
                INSERT INTO open_positions (item_name, buy_price, offer_id)
                VALUES (?, ?, ?)
            ''', (item_name, buy_price, offer_id))
            row_id = cursor.lastrowid
        logger.info(f"[TRADE-HISTORY] BUY {item_name} @ ${buy_price:.2f} (pos_id={row_id})")
        return row_id

    @with_db_retry(operation_name="profit_tracker.forget_buy")
    @_locked
    def forget_buy(self, item_name: str, buy_price: float) -> None:
        """The item was never delivered: its price must not become the cost of the next copy."""
        with self.conn:
            self.conn.execute('''
                DELETE FROM open_positions WHERE id = (
                    SELECT id FROM open_positions
                    WHERE item_name = ? AND ABS(buy_price - ?) < 0.005 AND sold = 0
                    ORDER BY id ASC LIMIT 1)
            ''', (item_name, buy_price))

    @with_db_retry(operation_name="profit_tracker.record_sell")
    @_locked
    def record_sell(self, item_name: str, sell_price: float, fee_rate: float = 0.05) -> dict:
        """Record a sell event. Links to earliest open buy, calculates profit.
        Returns dict with buy_price, net_profit, hold_days, or error."""
        # Find earliest unsold position for this item
        row = self.conn.execute('''
            SELECT id, buy_price, buy_date FROM open_positions
            WHERE item_name = ? AND sold = 0
            ORDER BY buy_date ASC LIMIT 1
        ''', (item_name,)).fetchone()

        if not row:
            # No matching buy — record as standalone sell
            logger.warning(f"[TRADE-HISTORY] SELL {item_name} @ ${sell_price:.2f} — NO MATCHING BUY")
            return {"error": "no_matching_buy", "sell_price": sell_price}

        pos_id = row["id"]
        buy_price = row["buy_price"]
        buy_date = row["buy_date"]

        # Calculate profit
        fee_amount = sell_price * fee_rate
        net_profit = (sell_price - fee_amount) - buy_price

        # Calculate hold days
        try:
            # CURRENT_TIMESTAMP is UTC: local now() added the timezone offset to every hold time
            buy_dt = datetime.fromisoformat(buy_date).replace(tzinfo=timezone.utc)
            hold_days = (datetime.now(timezone.utc) - buy_dt).total_seconds() / 86400
        except (ValueError, TypeError):
            hold_days = 0.0

        with self.conn:
            # Mark position as sold
            self.conn.execute('UPDATE open_positions SET sold = 1 WHERE id = ?', (pos_id,))

            # Record completed trade
            self.conn.execute('''
                INSERT INTO trades (item_name, buy_price, sell_price, fee_amount, net_profit)
                VALUES (?, ?, ?, ?, ?)
            ''', (item_name, buy_price, sell_price, fee_amount, net_profit))

            # Upsert daily PnL
            today = datetime.now().date().isoformat()
            self.conn.execute('''
                INSERT INTO daily_pnl (date, total_profit, trades_count)
                VALUES (?, ?, 1)
                ON CONFLICT(date) DO UPDATE SET
                    total_profit = total_profit + ?,
                    trades_count = trades_count + 1
            ''', (today, net_profit, net_profit))

        logger.info(
            f"[TRADE-HISTORY] SELL {item_name}: bought ${buy_price:.2f} -> sold ${sell_price:.2f} "
            f"in {hold_days:.1f}d (profit ${net_profit:.2f})"
        )
        return {
            "buy_price": buy_price,
            "sell_price": sell_price,
            "fee_amount": fee_amount,
            "net_profit": net_profit,
            "hold_days": hold_days,
        }

    @with_db_retry(operation_name="profit_tracker.record_revert")
    @_locked
    def record_revert(self, item_name: str, sell_price: float) -> bool:
        """Undo the latest record_sell of this item at this price: the sale was reverted.

        The trade leaves the statistics (win rate, Kelly) and the buy is open again.
        """
        trade = self.conn.execute('''
            SELECT id, buy_price, net_profit, date(trade_date, 'localtime') AS day FROM trades
            WHERE item_name = ? AND ABS(sell_price - ?) < 0.005
            ORDER BY id DESC LIMIT 1
        ''', (item_name, sell_price)).fetchone()
        if not trade:
            logger.warning(f"[TRADE-HISTORY] REVERT {item_name} @ ${sell_price:.2f} — NO MATCHING SELL")
            return False
        with self.conn:
            self.conn.execute('DELETE FROM trades WHERE id = ?', (trade["id"],))
            self.conn.execute('''
                UPDATE open_positions SET sold = 0 WHERE id = (
                    SELECT id FROM open_positions
                    WHERE item_name = ? AND buy_price = ? AND sold = 1 ORDER BY id DESC LIMIT 1)
            ''', (item_name, trade["buy_price"]))
            self.conn.execute('''
                UPDATE daily_pnl SET total_profit = total_profit - ?, trades_count = trades_count - 1
                WHERE date = ?
            ''', (trade["net_profit"], trade["day"]))
        logger.info(f"[TRADE-HISTORY] REVERT {item_name}: ${trade['net_profit']:+.2f} taken back")
        return True

    @_locked
    def get_recent_trades(self, item_name: str | None = None, days: int = 30) -> list[dict]:
        """Get recent trades, newest first: for one title, or for all titles when it is None."""
        cutoff = datetime.now().date().isoformat()
        rows = self.conn.execute('''
            SELECT item_name, buy_price, sell_price, net_profit, trade_date
            FROM trades
            WHERE (? IS NULL OR item_name = ?) AND trade_date >= datetime(?, '-' || ? || ' days')
            ORDER BY trade_date DESC
        ''', (item_name, item_name, cutoff, days)).fetchall()
        return [dict(r) for r in rows]

    @_locked
    def close(self):
        """v12.8: Clean shutdown with WAL checkpoint."""
        if self.conn:
            with contextlib.suppress(Exception):
                self.conn.execute("PRAGMA wal_checkpoint(FULL)")
            self.conn.close()

# Global DB instance for easy access
db = ProfitTrackerDB()

# v15.5: Register shutdown hook for clean WAL checkpoint
import atexit as _atexit  # noqa: E402  # Late import for dependency

_atexit.register(db.close)
