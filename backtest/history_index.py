"""O6 (2026-12-07): in-memory index of ``price_history`` for the backtest process.

Result-preserving speed-up. Profile P1: ~61% of M1 run time was
``PumpDetector.check_price`` -> ``price_db.get_recent_prices(title, days=2)``
for all 300 titles on every tick (SQL fetch of up to 576 rows per title).

While installed (only inside the isolated backtest process):
- ``record_prices_batch`` still writes to SQLite (original method) and also
  appends the same rows (``price > 0``, ``recorded_at = clock.now_ts()``,
  REAL affinity -> ``float``) to a per-title list sorted by ``recorded_at``;
- ``get_recent_prices`` is served from that list with the SQL semantics:
  ``recorded_at > now - days*86400``, ``ORDER BY recorded_at DESC``;
  equal timestamps keep insertion order (as ``rowid`` in SQLite);
- ``cleanup_old_prices`` runs the original DELETE and prunes the index.
All other ``price_history`` readers keep reading SQLite. ``src/`` is not changed.
"""

from __future__ import annotations

import bisect
from typing import Any

from src.utils import clock

_PATCHED = ("record_prices_batch", "get_recent_prices", "cleanup_old_prices")


class HistoryIndex:
    """Per-title sorted mirror of ``price_history`` bound to one PriceHistoryDB instance."""

    def __init__(self, db: Any) -> None:
        self._db = db
        self._ts: dict[str, list[float]] = {}
        self._rows: dict[str, list[tuple[float, float]]] = {}
        self._tie_titles: set[str] = set()
        self.ties = 0
        self.installed = False

    def _add(self, name: str, price: float, ts: float) -> None:
        tl = self._ts.setdefault(name, [])
        rl = self._rows.setdefault(name, [])
        i = bisect.bisect_right(tl, ts)
        if (i > 0 and tl[i - 1] == ts) or (i < len(tl) and tl[i] == ts):
            self._tie_titles.add(name)
            self.ties += 1
        tl.insert(i, ts)
        rl.insert(i, (price, ts))

    def _load_existing(self) -> None:
        rows = self._db.history_conn.execute(
            "SELECT hash_name, price, recorded_at FROM price_history ORDER BY id ASC"
        ).fetchall()
        for r in rows:
            self._add(r["hash_name"], r["price"], r["recorded_at"])

    def install(self) -> None:
        if self.installed:
            return
        db = self._db
        orig_record = db.record_prices_batch
        orig_cleanup = db.cleanup_old_prices
        index = self

        def record_prices_batch(prices: list[tuple[str, float, str]]) -> int:
            n = orig_record(prices)
            if n:
                now = float(clock.now_ts())
                with db._history_lock_ctx():
                    for h, p, _s in prices:
                        if p > 0:
                            index._add(h, float(p), now)
            return n

        def get_recent_prices(hash_name: str, days: int = 7) -> list[tuple[float, float]]:
            cutoff = clock.now_ts() - (days * 86400)
            with db._history_lock_ctx():
                tl = index._ts.get(hash_name)
                if not tl:
                    return []
                seg = index._rows[hash_name][bisect.bisect_right(tl, cutoff):]
                if hash_name in index._tie_titles:
                    return sorted(seg, key=lambda r: r[1], reverse=True)
                return seg[::-1]

        def cleanup_old_prices(days: int = 30) -> int:
            deleted = orig_cleanup(days)
            cutoff = clock.now_ts() - (days * 86400)
            with db._history_lock_ctx():
                for name, tl in index._ts.items():
                    j = bisect.bisect_left(tl, cutoff)
                    if j:
                        del tl[:j]
                        del index._rows[name][:j]
            return deleted

        with db._history_lock_ctx():
            self._load_existing()
        db.record_prices_batch = record_prices_batch
        db.get_recent_prices = get_recent_prices
        db.cleanup_old_prices = cleanup_old_prices
        self.installed = True

    def uninstall(self) -> None:
        if not self.installed:
            return
        for name in _PATCHED:
            self._db.__dict__.pop(name, None)
        self.installed = False
