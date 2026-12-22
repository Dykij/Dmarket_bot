"""Reopening the state database must keep the data and leave the schema alone.

Schema setup runs on every start (_init_schemas): repeated opens must be idempotent.
Restart/backup-style check, no network.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.db.price_history.core import PriceHistoryDB


def _schema(db: PriceHistoryDB) -> list[tuple[str, str]]:
    rows = db.state_conn.execute(
        "SELECT type, name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' ORDER BY name"
    ).fetchall()
    return [(r[0], r[1]) for r in rows]


@pytest.mark.parametrize("reopen_count", [1, 3])
def test_reopen_keeps_rows_and_schema(tmp_path: Path, monkeypatch, reopen_count: int) -> None:
    monkeypatch.setenv("DMARKET_DATA_DIR", str(tmp_path))
    db = PriceHistoryDB()
    db.state_conn.execute("CREATE TABLE IF NOT EXISTS _probe (x TEXT)")
    db.state_conn.execute("INSERT INTO _probe (x) VALUES ('kept')")
    db.state_conn.commit()
    schema_before = _schema(db)
    db.state_conn.close()
    db.history_conn.close()

    for _ in range(reopen_count):
        again = PriceHistoryDB()
        assert _schema(again) == schema_before
        assert again.state_conn.execute("SELECT x FROM _probe").fetchall()[0][0] == "kept"
        again.state_conn.close()
        again.history_conn.close()


def test_corrupt_state_file_fails_loudly_and_is_not_overwritten(tmp_path: Path, monkeypatch) -> None:
    """A damaged state DB must stop start-up and stay on disk, never be silently replaced."""
    monkeypatch.setenv("DMARKET_DATA_DIR", str(tmp_path))
    garbage = b"not a sqlite file" * 200
    (tmp_path / "dmarket_state.db").write_bytes(garbage)
    with pytest.raises(Exception, match="not a database|malformed"):
        PriceHistoryDB()
    assert (tmp_path / "dmarket_state.db").read_bytes() == garbage
