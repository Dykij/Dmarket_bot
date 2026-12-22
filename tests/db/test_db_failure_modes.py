"""Failure modes of the SQLite layer: read-only folder, damaged file, failed copy before a
migration, disk full, a process killed mid-write, two processes on one DB, retention.

Subprocess tests run the same code with a different DMARKET_DATA_DIR (temp). No network.
"""

from __future__ import annotations

import os
import signal
import sqlite3
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

from src.db import backup
from src.db.price_history.core import PriceHistoryDB

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture()
def data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("DMARKET_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("DMARKET_BACKUP_DIR", str(tmp_path / "backups"))
    return tmp_path


def _run(code: str, data: Path, timeout: int = 60) -> subprocess.CompletedProcess:
    env = dict(os.environ, DMARKET_DATA_DIR=str(data), DRY_RUN="true", PYTHONPATH=str(REPO))
    code = f"import sys; sys.path.insert(0, {str(REPO)!r})\n" + textwrap.dedent(code)
    return subprocess.run(
        [sys.executable, "-I", "-B", "-c", code],
        capture_output=True, text=True, timeout=timeout, env=env, cwd=str(REPO),
    )


@pytest.fixture()
def read_only(data_dir: Path):
    """data/ as on the Deck: r-xr-xr-x, owned by the user, files writable, DB already migrated."""
    if os.geteuid() == 0:
        pytest.skip("root ignores folder permissions")
    PriceHistoryDB().close()
    yield data_dir
    data_dir.chmod(0o755)


def test_read_only_folder_with_wal_files_still_starts(read_only: Path) -> None:
    """It worked before the backups existed: no migration is due, so no copy is needed."""
    for name in ("dmarket_state.db", "dmarket_history.db"):
        for suffix in ("-wal", "-shm"):
            (read_only / f"{name}{suffix}").touch()
    read_only.chmod(0o555)
    db = PriceHistoryDB()
    db.add_virtual_item("AK", 1.0)
    db.close()


def test_read_only_folder_without_wal_files_says_what_to_do(read_only: Path) -> None:
    read_only.chmod(0o555)
    with pytest.raises(RuntimeError, match="DMARKET_DATA_DIR"):
        PriceHistoryDB()


def test_read_only_folder_with_a_migration_due_asks_for_a_backup_dir(read_only: Path, monkeypatch) -> None:
    state = read_only / "dmarket_state.db"
    with sqlite3.connect(state) as c:
        c.execute("DELETE FROM schema_version")
    c.close()
    for name in ("dmarket_state.db", "dmarket_history.db"):
        for suffix in ("-wal", "-shm"):
            (read_only / f"{name}{suffix}").touch()
    read_only.chmod(0o555)
    with pytest.raises(RuntimeError, match="export DMARKET_BACKUP_DIR"):
        PriceHistoryDB()


def test_disk_full_during_a_live_write_keeps_committed_rows(data_dir: Path) -> None:
    PriceHistoryDB().close()
    out = _run("""
        import resource
        from src.db.price_history.core import PriceHistoryDB
        db = PriceHistoryDB()
        resource.setrlimit(resource.RLIMIT_FSIZE, (400_000, 400_000))
        done = 0
        try:
            while done < 5000:
                db.add_virtual_item("x" * 500, 1.0)
                done += 1
        except Exception as e:
            print(type(e).__name__, "|", done, flush=True)
        import os; os._exit(0)
    """, data_dir)
    kind, done = out.stdout.strip().split(" | ")
    assert kind == "OperationalError" and 0 < int(done) < 5000
    db = PriceHistoryDB()
    try:
        assert db.state_conn.execute("SELECT COUNT(*) FROM virtual_inventory").fetchone()[0] == int(done)
    finally:
        db.close()


def test_db_path_that_cannot_be_opened_names_the_folder(data_dir: Path) -> None:
    (data_dir / "dmarket_state.db").mkdir()  # a folder where the DB file should be
    with pytest.raises(RuntimeError, match="DMARKET_DATA_DIR"):
        PriceHistoryDB()


def test_damaged_page_stops_start_and_file_is_not_changed(data_dir: Path) -> None:
    db = PriceHistoryDB()
    for i in range(3000):
        db.add_virtual_item(f"item-{i}", 1.0)
    db.close()
    path = data_dir / "dmarket_state.db"
    with sqlite3.connect(path) as c:
        c.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    c.close()
    raw = bytearray(path.read_bytes())
    page = 4096
    for off in range(page * 3, page * 3 + 512):  # scribble over one page of the table
        raw[off] = 0xFF
    path.write_bytes(bytes(raw))
    before = path.read_bytes()
    with pytest.raises((sqlite3.DatabaseError, RuntimeError)):
        PriceHistoryDB()
    assert path.read_bytes() == before


def test_failed_copy_before_migration_stops_start_and_keeps_old_schema(data_dir: Path, monkeypatch) -> None:
    with sqlite3.connect(data_dir / "dmarket_state.db") as old:
        old.execute("CREATE TABLE virtual_inventory (id INTEGER PRIMARY KEY, hash_name TEXT NOT NULL,"
                    " buy_price REAL NOT NULL, sell_price REAL, fee_paid REAL, profit REAL,"
                    " status TEXT NOT NULL DEFAULT 'idle', acquired_at REAL NOT NULL, sold_at REAL)")
        old.execute("INSERT INTO virtual_inventory (hash_name, buy_price, acquired_at) VALUES ('AK', 1, 1)")
    old.close()
    blocker = data_dir / "not_a_folder"
    blocker.write_text("x")
    monkeypatch.setenv("DMARKET_BACKUP_DIR", str(blocker))
    with pytest.raises(RuntimeError, match="DMARKET_BACKUP_DIR"):
        PriceHistoryDB()
    with sqlite3.connect(data_dir / "dmarket_state.db") as c:
        cols = {r[1] for r in c.execute("PRAGMA table_info(virtual_inventory)")}
        assert "exclusive" not in cols
        assert c.execute("SELECT COUNT(*) FROM virtual_inventory").fetchone()[0] == 1
    c.close()


def test_disk_full_during_copy_leaves_no_final_file(data_dir: Path) -> None:
    db = PriceHistoryDB()
    db.add_virtual_item("AK", 1.0)
    db.close()
    code = """
        import resource, sqlite3
        from src.db import backup
        from pathlib import Path
        resource.setrlimit(resource.RLIMIT_FSIZE, (4096, 4096))  # the copy cannot grow past 4 KB
        try:
            backup.snapshot(Path(%r), Path(%r) / "bk", "daily")
            print("NO ERROR")
        except Exception as e:
            print("ERR", type(e).__name__)
    """ % (str(data_dir / "dmarket_state.db"), str(data_dir))
    out = _run(code, data_dir)
    assert "ERR" in out.stdout, out.stdout + out.stderr
    assert list((data_dir / "bk").iterdir()) == []  # neither a copy nor temp files
    # the live DB is still whole
    chk = PriceHistoryDB()
    try:
        assert chk.state_conn.execute("PRAGMA quick_check").fetchone()[0] == "ok"
    finally:
        chk.close()


def test_killed_mid_write_restarts_on_whole_batches(data_dir: Path) -> None:
    db = PriceHistoryDB()
    db.close()
    code = """
        import sqlite3
        c = sqlite3.connect(%r, timeout=5)
        i = 0
        while True:
            with c:  # one transaction per batch of 50 rows
                for _ in range(50):
                    c.execute("INSERT INTO virtual_inventory (hash_name, buy_price, acquired_at) VALUES ('K', 1, 1)")
            i += 1
            print(i, flush=True)
    """ % str(data_dir / "dmarket_state.db")
    env = dict(os.environ, DMARKET_DATA_DIR=str(data_dir), PYTHONPATH=str(REPO))
    proc = subprocess.Popen([sys.executable, "-I", "-B", "-c", textwrap.dedent(code)],
                            stdout=subprocess.PIPE, text=True, env=env)
    batches = 0
    for line in proc.stdout:
        batches = int(line)
        if batches >= 30:
            break
    proc.send_signal(signal.SIGKILL)
    proc.wait()
    again = PriceHistoryDB()
    try:
        n = again.state_conn.execute("SELECT COUNT(*) FROM virtual_inventory").fetchone()[0]
        assert again.state_conn.execute("PRAGMA quick_check").fetchone()[0] == "ok"
        assert n % 50 == 0, f"partial batch survived: {n} rows"
        assert n >= batches * 50
    finally:
        again.close()


def test_two_processes_write_one_db_without_lock_errors(data_dir: Path) -> None:
    db = PriceHistoryDB()
    db.close()
    code = """
        import os, sys
        sys.path.insert(0, %r)
        from src.db.price_history.core import PriceHistoryDB
        db = PriceHistoryDB()
        for i in range(300):
            db.add_virtual_item(f"child-{i}", 1.0)
        db.close()
        print("CHILD OK")
    """ % str(REPO)
    env = dict(os.environ, DMARKET_DATA_DIR=str(data_dir), DRY_RUN="true", PYTHONPATH=str(REPO))
    child = subprocess.Popen([sys.executable, "-I", "-B", "-c", textwrap.dedent(code)],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)
    mine = PriceHistoryDB()
    try:
        for i in range(300):
            mine.add_virtual_item(f"parent-{i}", 1.0)
        out, err = child.communicate(timeout=120)
        assert "CHILD OK" in out, err
        n = mine.state_conn.execute("SELECT COUNT(*) FROM virtual_inventory").fetchone()[0]
        assert n == 600
    finally:
        mine.close()


def test_writer_waits_for_a_held_lock_within_busy_timeout(data_dir: Path) -> None:
    db = PriceHistoryDB()
    db.close()
    holder_code = """
        import sqlite3, time
        c = sqlite3.connect(%r)
        c.execute("BEGIN IMMEDIATE")
        c.execute("INSERT INTO virtual_inventory (hash_name, buy_price, acquired_at) VALUES ('H', 1, 1)")
        print("LOCKED", flush=True)
        time.sleep(1.5)
        c.commit()
    """ % str(data_dir / "dmarket_state.db")
    holder = subprocess.Popen([sys.executable, "-I", "-B", "-c", textwrap.dedent(holder_code)],
                              stdout=subprocess.PIPE, text=True)
    assert holder.stdout.readline().strip() == "LOCKED"
    started = time.monotonic()
    again = PriceHistoryDB()
    try:
        again.add_virtual_item("after-lock", 1.0)
        assert time.monotonic() - started >= 1.0  # it really waited for the holder
        assert again.state_conn.execute("SELECT COUNT(*) FROM virtual_inventory").fetchone()[0] == 2
    finally:
        again.close()
        holder.wait(timeout=30)


def test_rotation_never_touches_the_live_db_or_manual_copies(tmp_path: Path) -> None:
    live = tmp_path / "dmarket_state.db"
    with sqlite3.connect(live) as c:
        c.execute("CREATE TABLE t (x)")
    c.close()
    dest = tmp_path / "bk"
    manual = dest / "dmarket_state-daily-keepme.db"  # hand-made, but looks like ours
    dest.mkdir()
    manual.write_bytes(b"hand copy")
    for _ in range(4):
        backup.snapshot(live, dest, "daily", keep=2)
    assert live.exists() and manual.read_bytes() == b"hand copy"
    assert len(list(dest.glob("dmarket_state-daily-2*.db"))) == 2
