"""Consistent SQLite backups through the backup API, with rotation and verified restore.

Why this module exists: the only backup the bot had was a git push of the raw .db files
(``scheduler._do_backup``), disabled by default, built in /tmp, and force-pushed. A raw file
copy of a WAL database can also be torn. ``sqlite3.Connection.backup`` copies a consistent
snapshot page by page, even while other connections write.

Rules:
- A backup is written to ``<name>.tmp`` first, checked with ``PRAGMA integrity_check``, and only
  then renamed to its final name. A failed backup never leaves a file that looks valid.
- Rotation deletes only files whose name matches ``<stem>-<label>-<timestamp>.db`` inside the
  backup directory, and keeps the newest ``keep``.
- ``restore`` never overwrites silently: the live file is moved aside first.
"""

from __future__ import annotations

import os
import sqlite3
import time
from pathlib import Path

from src.utils.data_dir import get_data_dir

_TS_FORMAT = "%Y%m%dT%H%M%S"


def default_backup_dir() -> Path:
    """DMARKET_BACKUP_DIR if set, otherwise <data dir>/backups. Created on demand."""
    env_dir = os.environ.get("DMARKET_BACKUP_DIR")
    path = Path(env_dir) if env_dir else get_data_dir() / "backups"
    path.mkdir(parents=True, exist_ok=True)
    return path


def verify(path: Path) -> None:
    """Raise if ``path`` is not an openable SQLite file that passes integrity_check."""
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        (result,) = conn.execute("PRAGMA integrity_check").fetchone()
    finally:
        conn.close()
    if result != "ok":
        raise sqlite3.DatabaseError(f"integrity_check failed for {path.name}: {result}")


def _copy(src: sqlite3.Connection, dest_file: Path) -> None:
    dst = sqlite3.connect(str(dest_file))
    try:
        src.backup(dst)
    finally:
        dst.close()


def _new_name(dest_dir: Path, stem: str, label: str) -> Path:
    """Unique, lexically sortable name: <stem>-<label>-<UTC time to the microsecond>.db"""
    now = time.time()
    while True:
        stamp = time.strftime(_TS_FORMAT, time.gmtime(now)) + f"{int((now % 1) * 1_000_000):06d}"
        final = dest_dir / f"{stem}-{label}-{stamp}.db"
        if not final.exists():
            return final
        now += 0.000001


def _finish(source_conn: sqlite3.Connection | None, src_path: Path | None, dest_dir: Path,
            stem: str, label: str, keep: int | None) -> Path:
    dest_dir.mkdir(parents=True, exist_ok=True)
    final = _new_name(dest_dir, stem, label)
    tmp = final.with_suffix(".db.tmp")
    try:
        if source_conn is not None:
            _copy(source_conn, tmp)
        else:
            assert src_path is not None
            opened = sqlite3.connect(f"file:{src_path}?mode=ro", uri=True)
            try:
                _copy(opened, tmp)
            finally:
                opened.close()
        verify(tmp)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    os.replace(tmp, final)
    if keep is not None:
        rotate(dest_dir, stem, label, keep)
    return final


def snapshot(src: Path, dest_dir: Path, label: str, keep: int | None = None) -> Path:
    """Copy the database file at ``src`` into ``dest_dir`` and return the backup's path.

    The copy is verified before it gets its final name. With ``keep`` set, older backups with
    the same ``label`` are deleted afterwards; the newest ``keep`` survive.
    """
    if not src.exists():
        raise FileNotFoundError(src)
    return _finish(None, src, dest_dir, src.stem, label, keep)


def snapshot_connection(conn: sqlite3.Connection, dest_dir: Path, stem: str, label: str,
                        keep: int | None = None) -> Path:
    """Like ``snapshot`` but from an open connection (the caller holds that connection's lock)."""
    return _finish(conn, None, dest_dir, stem, label, keep)


def rotate(dest_dir: Path, stem: str, label: str, keep: int) -> list[Path]:
    """Delete all but the newest ``keep`` backups of ``stem``/``label``. Returns deleted paths."""
    files = sorted(dest_dir.glob(f"{stem}-{label}-*.db"), key=lambda p: p.name)
    doomed = files[:-keep] if keep > 0 else files
    for path in doomed:
        path.unlink(missing_ok=True)
    return doomed


def restore(backup_file: Path, target: Path) -> Path | None:
    """Put ``backup_file`` in place of ``target``.

    The live file and its -wal/-shm companions are moved aside (never deleted), so committed
    rows that were still in the WAL survive. Returns the moved-aside main file, if there was one.
    """
    verify(backup_file)
    old: Path | None = None
    if target.exists():
        old = target.with_name(f"{target.name}.replaced-{time.strftime(_TS_FORMAT, time.gmtime())}")
        os.replace(target, old)
        for suffix in ("-wal", "-shm"):
            companion = Path(f"{target}{suffix}")
            if companion.exists():
                os.replace(companion, Path(f"{old}{suffix}"))
    source = sqlite3.connect(f"file:{backup_file}?mode=ro", uri=True)
    try:
        _copy(source, target)
    finally:
        source.close()
    verify(target)
    return old
