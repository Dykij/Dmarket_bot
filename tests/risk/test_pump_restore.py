"""The pump blacklist survives a restart: real SQLite in a temp folder, a new detector each time.

The mock database of _pump_helpers.py returns every column, so it cannot see a SELECT that misses some.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Iterator
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.core.target_sniping.core import SnipingLoop
from src.db.price_history.core import PriceHistoryDB
from src.risk.pump_detector import PumpDetector

TITLE = "AK-47 | Redline (Field-Tested)"


@pytest.fixture
def db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[PriceHistoryDB]:
    monkeypatch.setenv("DMARKET_DATA_DIR", str(tmp_path))
    database = PriceHistoryDB()
    yield database
    database.close()


def _block(db: PriceHistoryDB, title: str, *, expires_in: float = 3600.0, alerted: bool = False) -> None:
    now = time.time()
    db.add_pump_blacklist_entry(title, 10.0, 12.5, 25.0, now - 60, now + expires_in, alerted)


@pytest.mark.parametrize("alerted", [True, False])
def test_every_field_is_restored(db: PriceHistoryDB, alerted: bool) -> None:
    now = time.time()
    db.add_pump_blacklist_entry(TITLE, 10.0, 12.5, 25.0, now - 60, now + 3600, alerted)
    detector = PumpDetector(price_db=db)

    assert detector.restore_from_disk() == 1

    assert detector.is_blacklisted(TITLE) is True
    alert = detector.get_active_blacklist()[0]
    assert (alert.hash_name, alert.old_price, alert.new_price, alert.pct_change) == (TITLE, 10.0, 12.5, 25.0)
    assert (alert.detected_at, alert.expires_at, alert.alerted) == (now - 60, now + 3600, alerted)


def test_restarted_bot_still_blocks_the_title(db: PriceHistoryDB, monkeypatch: pytest.MonkeyPatch) -> None:
    _block(db, TITLE)
    monkeypatch.setattr("src.core.target_sniping.core.price_db", db)

    loop = SnipingLoop(MagicMock())

    assert loop.risk.pump_detector is loop.pump_detector
    assert loop.pump_detector.is_blacklisted(TITLE) is True


def test_expired_entry_is_not_restored(db: PriceHistoryDB) -> None:
    _block(db, "expired", expires_in=-1.0)
    _block(db, TITLE)
    detector = PumpDetector(price_db=db)

    assert detector.restore_from_disk() == 1

    assert detector.is_blacklisted("expired") is False
    assert detector.is_blacklisted(TITLE) is True


@pytest.mark.parametrize("column", ["old_price", "new_price", "pct_change", "detected_at", "expires_at"])
def test_one_broken_entry_does_not_stop_the_others(
    db: PriceHistoryDB, caplog: pytest.LogCaptureFixture, column: str
) -> None:
    for title in ("first", "broken", "last"):
        _block(db, title)
    with db.state_conn:
        db.state_conn.execute(f"UPDATE pump_blacklist SET {column} = 'garbage' WHERE hash_name = 'broken'")
    detector = PumpDetector(price_db=db)

    with caplog.at_level(logging.WARNING, logger="PumpDetector"):
        assert detector.restore_from_disk() == 2

    assert {a.hash_name for a in detector.get_active_blacklist()} == {"first", "last"}
    assert [r.getMessage() for r in caplog.records if "broken" in r.getMessage()] != []


def test_unread_blacklist_is_a_warning_with_the_type_only(db: PriceHistoryDB, caplog: pytest.LogCaptureFixture) -> None:
    with db.state_conn:
        db.state_conn.execute("DROP TABLE pump_blacklist")
    detector = PumpDetector(price_db=db)

    with caplog.at_level(logging.DEBUG, logger="PumpDetector"):
        caplog.clear()
        assert detector.restore_from_disk() == 0

    assert [r.levelname for r in caplog.records] == ["WARNING"]
    assert "OperationalError" in caplog.text
    assert "no such table" not in caplog.text


async def test_restoring_twice_sends_no_second_alert(db: PriceHistoryDB) -> None:
    now = time.time()
    with db.history_conn:
        for price, age in ((3.0, 60), (3.0, 600), (2.0, 3700)):
            db.history_conn.execute(
                "INSERT INTO price_history (hash_name, price, source, recorded_at) VALUES (?, ?, ?, ?)",
                (TITLE, price, "dmarket", now - age),
            )
    notifier = MagicMock(custom=AsyncMock())
    assert PumpDetector(price_db=db, notifier=notifier).check_price(TITLE, 3.0) is not None

    restarted = PumpDetector(price_db=db, notifier=notifier)
    for _ in range(2):
        assert restarted.restore_from_disk() == 1
        assert restarted.check_price(TITLE, 3.0) is None
    await asyncio.sleep(0)

    notifier.custom.assert_called_once()
    assert len(restarted.get_active_blacklist()) == 1
