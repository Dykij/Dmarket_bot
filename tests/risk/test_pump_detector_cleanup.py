"""PumpDetector.cleanup_expired: expired blacklist entries are removed, active ones stay."""

from __future__ import annotations

import time
from unittest.mock import MagicMock

from src.risk.pump_detector import PumpAlert, PumpDetector


def _make_detector() -> PumpDetector:
    return PumpDetector(
        price_db=MagicMock(),
        notifier=MagicMock(),
        threshold_pct=15.0,
        window_seconds=3600,
        blacklist_seconds=86400,
    )


class TestCleanupExpired:

    def test_cleanup_expired_blacklist(self) -> None:
        """cleanup_expired removes expired blacklist entries."""
        det = _make_detector()
        # Add an expired entry
        det._blacklist["Expired Item"] = PumpAlert(
            hash_name="Expired Item",
            old_price=10.0,
            new_price=12.0,
            pct_change=20.0,
            detected_at=time.time() - 100,
            expires_at=time.time() - 1,  # expired
        )
        # Add an active entry
        det._blacklist["Active Item"] = PumpAlert(
            hash_name="Active Item",
            old_price=10.0,
            new_price=12.0,
            pct_change=20.0,
            detected_at=time.time(),
            expires_at=time.time() + 3600,  # still active
        )

        removed = det.cleanup_expired()
        assert removed == 1
        assert "Expired Item" not in det._blacklist
        assert "Active Item" in det._blacklist

    def test_cleanup_returns_zero_when_nothing_expired(self) -> None:
        det = _make_detector()
        det._blacklist["Active Item"] = PumpAlert(
            hash_name="Active Item",
            old_price=10.0,
            new_price=12.0,
            pct_change=20.0,
            detected_at=time.time(),
            expires_at=time.time() + 3600,
        )

        removed = det.cleanup_expired()
        assert removed == 0

    def test_cleanup_empty_blacklist(self) -> None:
        det = _make_detector()
        removed = det.cleanup_expired()
        assert removed == 0
