"""Upgrade of an older state database: missing columns are added, rows are kept.

Simulates an old file by dropping a column that a later version added (SQLite >= 3.35).
Rollback is not a migration: the old bot ignores extra columns, so the file stays readable.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from src.db.price_history.core import PriceHistoryDB


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {r[1] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}


@pytest.mark.skipif(sqlite3.sqlite_version_info < (3, 35), reason="DROP COLUMN needs SQLite 3.35")
def test_missing_column_is_added_and_rows_survive(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("DMARKET_DATA_DIR", str(tmp_path))
    db = PriceHistoryDB()
    db.state_conn.execute(
        "INSERT INTO virtual_inventory (hash_name, buy_price, status, acquired_at) VALUES ('Legacy Item', 1.5, 'idle', 1700000000)"
    )
    db.state_conn.commit()
    db.state_conn.close()
    db.history_conn.close()

    raw = sqlite3.connect(tmp_path / "dmarket_state.db")
    assert "exclusive" in _columns(raw, "virtual_inventory")
    raw.execute("ALTER TABLE virtual_inventory DROP COLUMN exclusive")  # the "old" file
    raw.commit()
    assert "exclusive" not in _columns(raw, "virtual_inventory")
    raw.close()

    upgraded = PriceHistoryDB()
    try:
        assert "exclusive" in _columns(upgraded.state_conn, "virtual_inventory")
        row = upgraded.state_conn.execute(
            "SELECT hash_name, buy_price, status, exclusive FROM virtual_inventory"
        ).fetchone()
        assert tuple(row) == ("Legacy Item", 1.5, "idle", 0)
    finally:
        upgraded.state_conn.close()
        upgraded.history_conn.close()


def test_old_file_with_extra_column_is_still_readable_by_a_plain_query(tmp_path: Path, monkeypatch) -> None:
    """Rollback check: an extra column added by a newer version must not break an old SELECT or INSERT."""
    monkeypatch.setenv("DMARKET_DATA_DIR", str(tmp_path))
    old_insert = (
        "INSERT INTO virtual_inventory (hash_name, buy_price, status, acquired_at) VALUES (?, 2.0, 'idle', 1700000000)"
    )
    db = PriceHistoryDB()
    db.state_conn.execute(old_insert, ("Item",))
    db.state_conn.commit()
    db.state_conn.close()
    db.history_conn.close()
    raw = sqlite3.connect(tmp_path / "dmarket_state.db")
    assert "from_newer_version" not in _columns(raw, "virtual_inventory")
    raw.execute("ALTER TABLE virtual_inventory ADD COLUMN from_newer_version TEXT")
    assert "from_newer_version" in _columns(raw, "virtual_inventory")
    raw.execute(old_insert, ("Item 2",))
    rows = raw.execute("SELECT hash_name, buy_price FROM virtual_inventory ORDER BY id").fetchall()
    assert rows == [("Item", 2.0), ("Item 2", 2.0)]
    raw.close()
