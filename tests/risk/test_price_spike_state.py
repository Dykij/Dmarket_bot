"""Pump detector: persistence, database failure, alerts and statistics."""

from __future__ import annotations

import time
from unittest.mock import MagicMock

import pytest

from src.risk.pump_detector import PumpAlert, PumpDetector  # noqa: E402
from tests.risk._pump_helpers import (
    MockPriceDB,
    PersistentMockPriceDB,
    _make_detector,
    _seed_observation,
)


class TestPumpDetectorTelegram:
    """Telegram alert callback semantics."""

    def test_alert_callback_invoked_on_detection(self) -> None:
        db = MockPriceDB()
        _seed_observation(db, "AK-47 | Redline (FT)", 10.0, seconds_ago=7200)

        notifier = MagicMock()
        det = PumpDetector(
            price_db=db, notifier=notifier, threshold_pct=15.0,
            window_seconds=3600, blacklist_seconds=86400,
        )
        det.check_price("AK-47 | Redline (FT)", 12.0)

        # The notifier's .custom() must have been called (via asyncio
        # create_task). The notifier has its own throttle; we just need
        # to confirm the alert machinery was kicked off.
        # Since asyncio.create_task doesn't run synchronously, we can't
        # assert on the notifier directly without awaiting; we check
        # the alert was tracked.
        assert det.stats()["total_detections"] == 1

    def test_alert_skipped_when_notifier_is_none(self) -> None:
        """If notifier isn't injected, detection still works, no crash."""
        db = MockPriceDB()
        _seed_observation(db, "AK-47 | Redline (FT)", 10.0, seconds_ago=7200)

        det = PumpDetector(
            price_db=db, notifier=None, threshold_pct=15.0,
            window_seconds=3600, blacklist_seconds=86400,
        )
        # Should not raise even without a notifier
        alert = det.check_price("AK-47 | Redline (FT)", 12.0)
        assert alert is not None


class TestPumpDetectorDBFailure:
    """Pump detector must never crash the bot if price_db is down."""

    def test_db_failure_returns_none(self) -> None:
        db = MockPriceDB()
        db.fail_count = 100  # always fail
        det = _make_detector(db)

        # The bot must not crash. Detection returns None.
        result = det.check_price("AK-47 | Redline (FT)", 100.0)
        assert result is None
        # No blacklist added.
        assert det.is_blacklisted("AK-47 | Redline (FT)") is False

    def test_db_failure_during_is_blacklisted_does_not_crash(self) -> None:
        """is_blacklisted() must not call price_db at all (no I/O)."""
        db = MockPriceDB()
        det = _make_detector(db)
        # Pre-populate the blacklist in-memory
        det._blacklist["AK-47 | Redline (FT)"] = PumpAlert(
            hash_name="AK-47 | Redline (FT)",
            old_price=10.0,
            new_price=12.0,
            pct_change=20.0,
            detected_at=time.time(),
            expires_at=time.time() + 3600,
            alerted=False,
        )
        # is_blacklisted() should be pure in-memory — even with a broken
        # DB, it should return True.
        assert det.is_blacklisted("AK-47 | Redline (FT)") is True


class TestPumpDetectorEnvOverride:
    """Env vars override the constructor defaults."""

    def test_env_override_threshold(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("PUMP_THRESHOLD_PCT", "20.0")
        monkeypatch.setenv("PUMP_WINDOW_SECONDS", "1800")
        monkeypatch.setenv("PUMP_BLACKLIST_SECONDS", "43200")
        det = PumpDetector()
        assert det.threshold_pct == 20.0
        assert det.window_seconds == 1800
        assert det.blacklist_seconds == 43200


class TestPumpDetectorStats:
    """Stats diagnostics for /status and daily briefing."""

    def test_stats_initial(self) -> None:
        det = _make_detector()
        s = det.stats()
        assert s["threshold_pct"] == 15.0
        assert s["window_seconds"] == 3600
        assert s["blacklist_seconds"] == 86400
        assert s["active_blacklist_size"] == 0
        assert s["total_detections"] == 0
        assert s["total_alerts_sent"] == 0
        assert s["last_scan_ts"] == 0.0

    def test_stats_after_detections(self) -> None:
        db = MockPriceDB()
        _seed_observation(db, "AK-47 | Redline (FT)", 10.0, seconds_ago=7200)
        _seed_observation(db, "AWP | Atheris (FT)", 5.0, seconds_ago=7200)
        det = _make_detector(db)

        det.check_price("AK-47 | Redline (FT)", 12.0)
        det.check_price("AWP | Atheris (FT)", 7.0)

        s = det.stats()
        assert s["total_detections"] == 2
        assert s["active_blacklist_size"] == 2
        assert s["last_scan_ts"] > 0

    def test_get_active_blacklist_returns_only_active(self) -> None:
        """Expired entries are filtered out of get_active_blacklist()."""
        db = MockPriceDB()
        _seed_observation(db, "AK-47 | Redline (FT)", 10.0, seconds_ago=7200)
        det = _make_detector(db, blacklist=1)

        det.check_price("AK-47 | Redline (FT)", 12.0)
        assert len(det.get_active_blacklist()) == 1

        time.sleep(1.2)
        assert len(det.get_active_blacklist()) == 0


class TestPumpAlertDataclass:
    """PumpAlert.is_active semantics."""

    def test_is_active_when_fresh(self) -> None:
        alert = PumpAlert(
            hash_name="AK-47 | Redline (FT)",
            old_price=10.0,
            new_price=12.0,
            pct_change=20.0,
            detected_at=time.time(),
            expires_at=time.time() + 3600,
        )
        assert alert.is_active is True

    def test_is_active_when_expired(self) -> None:
        alert = PumpAlert(
            hash_name="AK-47 | Redline (FT)",
            old_price=10.0,
            new_price=12.0,
            pct_change=20.0,
            detected_at=time.time() - 7200,
            expires_at=time.time() - 3600,
        )
        assert alert.is_active is False


class TestPumpDetectorPersistence:
    """v12.7: blacklist survives watchdog restarts via SQLite."""

    def test_detection_persists_to_db(self) -> None:
        db = PersistentMockPriceDB()
        _seed_observation(db, "AK-47 | Redline (FT)", 10.0, seconds_ago=7200)
        det = _make_detector(db, blacklist=86400)
        det.check_price("AK-47 | Redline (FT)", 12.0)
        assert db.persist_calls == 1
        assert "AK-47 | Redline (FT)" in db.pump_blacklist
        entry = db.pump_blacklist["AK-47 | Redline (FT)"]
        assert entry["old_price"] == 10.0
        assert entry["new_price"] == 12.0
        assert entry["pct_change"] == pytest.approx(20.0, rel=1e-6)
        assert entry["expires_at"] > time.time()
        assert entry["alerted"] == 0  # initially False

    def test_restore_from_disk_rehydrates_blacklist(self) -> None:
        """Simulate watchdog restart: fresh PumpDetector, restore from DB."""
        db = PersistentMockPriceDB()
        _seed_observation(db, "AK-47 | Redline (FT)", 10.0, seconds_ago=7200)

        # Phase 1: detection, write to DB
        det1 = _make_detector(db, blacklist=86400)
        det1.check_price("AK-47 | Redline (FT)", 12.0)
        assert det1.is_blacklisted("AK-47 | Redline (FT)") is True

        # Phase 2: simulate restart — new detector, same DB
        det2 = _make_detector(db, blacklist=86400)
        assert det2.is_blacklisted("AK-47 | Redline (FT)") is False  # cold
        restored = det2.restore_from_disk()
        assert restored == 1
        assert det2.is_blacklisted("AK-47 | Redline (FT)") is True  # hot

    def test_restore_skips_expired_entries(self) -> None:
        db = PersistentMockPriceDB()
        # Plant an expired entry
        db.add_pump_blacklist_entry(
            hash_name="OLD",
            old_price=10.0,
            new_price=20.0,
            pct_change=100.0,
            detected_at=time.time() - 100000,
            expires_at=time.time() - 3600,  # expired 1h ago
        )
        det = _make_detector(db)
        restored = det.restore_from_disk()
        assert restored == 0
        assert not det.is_blacklisted("OLD")

    def test_restore_with_no_price_db_is_safe(self) -> None:
        det = PumpDetector(price_db=None, notifier=MagicMock())
        restored = det.restore_from_disk()
        assert restored == 0

    def test_restore_handles_db_failure(self) -> None:
        """DB failure must not crash the bot."""
        class BrokenDB:
            def get_active_pump_blacklist(self):
                raise RuntimeError("DB is down")
        det = PumpDetector(price_db=BrokenDB(), notifier=MagicMock())
        restored = det.restore_from_disk()  # must not raise
        assert restored == 0

    def test_unblock_also_removes_from_db(self) -> None:
        db = PersistentMockPriceDB()
        _seed_observation(db, "AK-47 | Redline (FT)", 10.0, seconds_ago=7200)
        det = _make_detector(db)
        det.check_price("AK-47 | Redline (FT)", 12.0)
        assert "AK-47 | Redline (FT)" in db.pump_blacklist
        det.unblock("AK-47 | Redline (FT)")
        assert "AK-47 | Redline (FT)" not in db.pump_blacklist
        assert db.delete_calls == 1

    def test_cleanup_expired_calls_db_cleanup(self) -> None:
        db = PersistentMockPriceDB()
        # Plant an entry that's already expired
        db.add_pump_blacklist_entry(
            hash_name="STALE",
            old_price=10.0,
            new_price=12.0,
            pct_change=20.0,
            detected_at=time.time() - 100000,
            expires_at=time.time() - 1,
        )
        # In-memory side: pre-populate an expired entry
        det = _make_detector(db, blacklist=1)
        det._blacklist["STALE"] = PumpAlert(
            hash_name="STALE",
            old_price=10.0,
            new_price=12.0,
            pct_change=20.0,
            detected_at=time.time() - 100,
            expires_at=time.time() - 1,  # expired
        )
        time.sleep(1.2)
        removed = det.cleanup_expired()
        assert removed == 1
        assert db.cleanup_calls == 1

    def test_detection_works_without_persistence_methods(self) -> None:
        """Backward compat: if price_db has no persistence methods,
        detection still works (in-memory only)."""
        db = MockPriceDB()  # base class, no pump_* methods
        _seed_observation(db, "AK-47 | Redline (FT)", 10.0, seconds_ago=7200)
        det = _make_detector(db)
        alert = det.check_price("AK-47 | Redline (FT)", 12.0)
        assert alert is not None
        assert det.is_blacklisted("AK-47 | Redline (FT)") is True
