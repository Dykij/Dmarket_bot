"""Shared helpers of the test_price_spike_detection family of tests."""

from __future__ import annotations

import sys
import time
from pathlib import Path
from typing import List, Tuple
from unittest.mock import MagicMock

from src.risk.pump_detector import PumpDetector  # noqa: E402

# Make src/ importable when running pytest from the repo root
_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))


# =====================================================================
# Helpers
# =====================================================================

class MockPriceDB:
    """
    In-memory stand-in for price_db.PriceHistoryDB.

    Mimics the two methods PumpDetector uses:
      - get_recent_prices(hash_name, days=2) -> List[(price, ts)]
    Observations are stored as (hash_name, price, ts) tuples so
    get_recent_prices can filter by title the same way the real
    price_history table does (WHERE hash_name = ?). The helper
    _seed_observation takes an explicit title and uses it as the
    filter key.
    """

    def __init__(self) -> None:
        self.observations: List[Tuple[str, float, float]] = []
        self.fail_count: int = 0  # for failure-injection tests

    def add(self, title: str, price: float, ts: float) -> None:
        self.observations.append((title, price, ts))

    def get_recent_prices(self, hash_name: str, days: int = 2) -> List[Tuple[float, float]]:
        if self.fail_count > 0:
            self.fail_count -= 1
            raise RuntimeError("simulated DB failure")
        cutoff = time.time() - (days * 86400)
        # Match real price_db: ORDER BY recorded_at DESC (latest first).
        rows = [
            (p, ts)
            for title, p, ts in self.observations
            if title == hash_name and ts > cutoff
        ]
        rows.sort(key=lambda r: r[1], reverse=True)
        return rows


def _seed_observation(db: MockPriceDB, title: str, price: float, seconds_ago: float) -> None:
    """Insert synthetic observations for PumpDetector baseline.
    
    v15.7: PumpDetector now requires len(recent) >= 3 and
    observations_in_window >= 2. We seed 3 observations:
    1. Old observation at seconds_ago (baseline reference)
    2. Two recent observations in the window (same price)
    """
    now = time.time()
    db.add(title, price, now - seconds_ago)  # baseline
    db.add(title, price, now - min(seconds_ago * 0.3, 600))  # in window
    db.add(title, price, now - min(seconds_ago * 0.1, 300))  # in window


def _make_detector(
    db: MockPriceDB | None = None,
    *,
    threshold: float = 15.0,
    window: int = 3600,
    blacklist: int = 86400,
) -> PumpDetector:
    """Build a detector with a mocked notifier (no real network)."""
    return PumpDetector(
        price_db=db if db is not None else MockPriceDB(),
        notifier=MagicMock(),  # not used unless check_price fires alert
        threshold_pct=threshold,
        window_seconds=window,
        blacklist_seconds=blacklist,
    )


# =====================================================================
# TestPumpDetectorPersistence (v12.7: SQLite-backed blacklist)
# =====================================================================

class FakePumpRow:
    """Stand-in for sqlite3.Row for the persistence layer tests."""
    def __init__(self, d: dict) -> None:
        self._d = d
    def __getitem__(self, k):
        return self._d[k]
    def keys(self):
        return self._d.keys()


class PersistentMockPriceDB(MockPriceDB):
    """
    Extends MockPriceDB with the new pump_blacklist persistence methods.
    Implements the same surface as price_db's real methods so we can
    test persistence without a real SQLite file.
    """

    def __init__(self) -> None:
        super().__init__()
        self.pump_blacklist: dict[str, dict] = {}
        self.persist_calls: int = 0
        self.delete_calls: int = 0
        self.cleanup_calls: int = 0

    def add_pump_blacklist_entry(self, hash_name, old_price, new_price,
                                 pct_change, detected_at, expires_at, alerted=False):
        self.persist_calls += 1
        self.pump_blacklist[hash_name] = {
            "hash_name": hash_name,
            "old_price": old_price,
            "new_price": new_price,
            "pct_change": pct_change,
            "detected_at": detected_at,
            "expires_at": expires_at,
            "alerted": 1 if alerted else 0,
        }

    def get_active_pump_blacklist(self):
        now = time.time()
        return [
            FakePumpRow(v)
            for v in self.pump_blacklist.values()
            if v["expires_at"] > now
        ]

    def delete_pump_blacklist_entry(self, hash_name):
        self.delete_calls += 1
        self.pump_blacklist.pop(hash_name, None)

    def cleanup_expired_pump_blacklist(self) -> int:
        self.cleanup_calls += 1
        now = time.time()
        expired = [k for k, v in self.pump_blacklist.items() if v["expires_at"] <= now]
        for k in expired:
            del self.pump_blacklist[k]
        return len(expired)

    def count_active_pump_blacklist(self) -> int:
        now = time.time()
        return sum(1 for v in self.pump_blacklist.values() if v["expires_at"] > now)

    def get_pump_blacklist_total_detections(self) -> int:
        return len(self.pump_blacklist)
