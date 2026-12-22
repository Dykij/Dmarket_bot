"""Backups leave only the copies (no -wal/-shm sidecars), include the trading DB, check free space
before copying, and skip a copy that was taken less than a day ago."""

from __future__ import annotations

import os
import shutil
import sqlite3
import time
from collections import namedtuple
from pathlib import Path

import pytest

from src.db import backup
from src.db.price_history.core import PriceHistoryDB


@pytest.fixture()
def data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("DMARKET_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("DMARKET_BACKUP_DIR", str(tmp_path / "backups"))
    return tmp_path


def test_backup_leaves_no_sidecar_files(data_dir: Path) -> None:
    db = PriceHistoryDB()
    db.add_virtual_item("AK", 1.0)
    dest = data_dir / "bk"
    db.backup(dest_dir=dest)
    db.close()
    names = sorted(os.listdir(dest))
    assert names and all(n.endswith(".db") for n in names), names


def test_backup_includes_the_trading_database(data_dir: Path) -> None:
    from src.db.profit_tracker import ProfitTrackerDB

    tracker = ProfitTrackerDB("dmarket_trading.db")
    tracker.record_buy("AK", 10.0, offer_id="o1")
    tracker.close()
    db = PriceHistoryDB()
    try:
        paths = db.backup(dest_dir=data_dir / "bk")
    finally:
        db.close()
    assert any(p.name.startswith("dmarket_trading-daily-") for p in paths), [p.name for p in paths]
    with sqlite3.connect(next(p for p in paths if "trading" in p.name)) as c:
        assert c.execute("SELECT COUNT(*) FROM open_positions").fetchone()[0] == 1


def test_low_free_space_refuses_the_copy_before_writing(data_dir: Path, monkeypatch) -> None:
    db = PriceHistoryDB()
    db.add_virtual_item("AK", 1.0)
    dest = data_dir / "bk"
    Usage = namedtuple("Usage", "total used free")
    monkeypatch.setattr(shutil, "disk_usage", lambda p: Usage(10**9, 10**9 - 1000, 1000))
    try:
        with pytest.raises(OSError, match="мало места"):
            db.backup(dest_dir=dest)
    finally:
        db.close()
    assert not dest.exists() or not any(dest.iterdir())


def test_daily_backup_is_skipped_when_one_is_fresh(data_dir: Path) -> None:
    db = PriceHistoryDB()
    try:
        first = db.backup(dest_dir=data_dir / "bk")
        assert len(first) >= 2
        assert db.backup(dest_dir=data_dir / "bk") == []  # taken seconds ago
        old = time.time() - 25 * 3600
        for p in first:
            os.utime(p, (old, old))
        assert len(db.backup(dest_dir=data_dir / "bk")) == len(first)
    finally:
        db.close()


def test_one_failed_copy_does_not_stop_the_others_and_is_retried(data_dir: Path, monkeypatch) -> None:
    from src.db.price_history import core

    db = PriceHistoryDB()
    dest = data_dir / "bk"
    real = core.snapshot

    def no_room_for_state(src, *a, **k):
        if src.name == "dmarket_state.db":
            raise OSError("мало места")
        return real(src, *a, **k)

    monkeypatch.setattr(core, "snapshot", no_room_for_state)
    try:
        with pytest.raises(OSError, match="dmarket_state.db"):
            db.backup(dest_dir=dest)
        assert [p.name[:15] for p in dest.iterdir()] == ["dmarket_history"]
        monkeypatch.setattr(core, "snapshot", real)
        assert [p.name[:13] for p in db.backup(dest_dir=dest)] == ["dmarket_state"]  # only the missing one
    finally:
        db.close()


def test_failed_restore_leaves_the_live_file_in_place(tmp_path: Path, monkeypatch) -> None:
    live = tmp_path / "live.db"
    with sqlite3.connect(live) as c:
        c.execute("CREATE TABLE t (x)")
    c.close()
    copy = backup.snapshot(live, tmp_path / "bk", "daily")
    before = live.read_bytes()
    monkeypatch.setattr(backup, "_copy", lambda *a: (_ for _ in ()).throw(OSError("disk")))
    with pytest.raises(OSError):
        backup.restore(copy, live)
    assert live.read_bytes() == before


def test_copies_are_private_like_the_live_database(data_dir: Path) -> None:
    db = PriceHistoryDB()
    try:
        assert {p.stat().st_mode & 0o777 for p in db.backup(dest_dir=data_dir / "bk")} == {0o600}
    finally:
        db.close()
