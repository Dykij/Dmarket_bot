"""Backups made with the SQLite backup API: consistent under writes, rotated, restorable.

No network; all files live in pytest's tmp_path.
"""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

import pytest

from src.db import backup


def _make_db(path: Path, rows: int) -> None:
    with sqlite3.connect(path) as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("DROP TABLE IF EXISTS kv")
        conn.execute("CREATE TABLE kv (k INTEGER PRIMARY KEY, v TEXT)")
        conn.executemany("INSERT INTO kv (k, v) VALUES (?, 'x')", [(i,) for i in range(rows)])
    conn.close()


def test_snapshot_is_a_valid_copy_of_a_wal_database(tmp_path: Path) -> None:
    src = tmp_path / "live.db"
    _make_db(src, 500)
    dest = backup.snapshot(src, tmp_path / "bk", label="manual")
    assert dest.parent == tmp_path / "bk"
    backup.verify(dest)
    with sqlite3.connect(dest) as c:
        assert c.execute("SELECT COUNT(*) FROM kv").fetchone()[0] == 500
    c.close()


def test_snapshot_under_concurrent_writes_is_consistent(tmp_path: Path) -> None:
    src = tmp_path / "live.db"
    _make_db(src, 10)
    stop = threading.Event()

    def write_loop() -> None:
        # The connection is created in the thread that uses it (sqlite3 objects are thread-bound).
        writer = sqlite3.connect(src, timeout=5)
        k = 1000
        try:
            while not stop.is_set():
                with writer:
                    writer.execute("INSERT INTO kv (k, v) VALUES (?, 'w')", (k,))
                k += 1
        finally:
            writer.close()

    t = threading.Thread(target=write_loop)
    t.start()
    try:
        dests = [backup.snapshot(src, tmp_path / "bk", label="busy") for _ in range(3)]
    finally:
        stop.set()
        t.join()
    for dest in dests:
        backup.verify(dest)  # integrity_check ok, file opens


def test_rotation_keeps_only_the_newest(tmp_path: Path) -> None:
    src = tmp_path / "live.db"
    _make_db(src, 3)
    for _ in range(5):
        backup.snapshot(src, tmp_path / "bk", label="daily", keep=2)
    assert len(list((tmp_path / "bk").glob("live-daily-*.db"))) == 2


def test_restore_puts_the_backup_in_place_and_keeps_the_old_file(tmp_path: Path) -> None:
    src = tmp_path / "live.db"
    _make_db(src, 7)
    dest = backup.snapshot(src, tmp_path / "bk", label="manual")
    _make_db(src, 2)  # the live file changes after the backup

    old = backup.restore(dest, src)
    assert old is not None and old.exists()
    with sqlite3.connect(src) as c:
        assert c.execute("SELECT COUNT(*) FROM kv").fetchone()[0] == 7
    c.close()
    with sqlite3.connect(old) as c:
        assert c.execute("SELECT COUNT(*) FROM kv").fetchone()[0] == 2
    c.close()


def test_corrupt_backup_is_rejected(tmp_path: Path) -> None:
    bad = tmp_path / "bad.db"
    bad.write_bytes(b"not a sqlite file" * 200)
    with pytest.raises(Exception):
        backup.verify(bad)


def test_snapshot_of_missing_file_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        backup.snapshot(tmp_path / "nope.db", tmp_path / "bk", label="manual")
