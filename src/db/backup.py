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

import errno
import os
import re
import shutil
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
        # The copy inherits WAL from the source. A plain file is needed: a WAL copy leaves
        # -wal/-shm sidecars behind when it is read and closed.
        dst.execute("PRAGMA journal_mode=DELETE")
        os.chmod(dest_file, 0o600)  # same as the live databases: owner only
    finally:
        dst.close()


def _drop_temp(tmp: Path) -> None:
    for suffix in ("", "-journal", "-wal", "-shm"):
        Path(f"{tmp}{suffix}").unlink(missing_ok=True)


def _ensure_space(needed: int, dest_dir: Path) -> None:
    """Refuse to start a copy that the free space cannot hold (copy + margin)."""
    need = int(needed * 1.2) + 64 * 1024 * 1024
    free = shutil.disk_usage(dest_dir).free
    if free < need:
        raise OSError(
            errno.ENOSPC,
            f"мало места в {dest_dir}: свободно {free // 2**20} МБ, нужно около {need // 2**20} МБ. "
            "Копия не начата.",
        )


def _db_size(conn: sqlite3.Connection) -> int:
    (pages,) = conn.execute("PRAGMA page_count").fetchone()
    (page_size,) = conn.execute("PRAGMA page_size").fetchone()
    return int(pages) * int(page_size)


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
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    final = _new_name(dest_dir, stem, label)
    tmp = final.with_suffix(".db.tmp")
    try:
        if source_conn is not None:
            _ensure_space(_db_size(source_conn), dest_dir)
            _copy(source_conn, tmp)
        else:
            assert src_path is not None
            opened = sqlite3.connect(f"file:{src_path}?mode=ro", uri=True)
            try:
                _ensure_space(_db_size(opened), dest_dir)
                _copy(opened, tmp)
            finally:
                opened.close()
        verify(tmp)
    except BaseException:
        _drop_temp(tmp)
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
    src = Path(src)
    if not src.exists():
        raise FileNotFoundError(src)
    return _finish(None, src, dest_dir, src.stem, label, keep)


def snapshot_connection(conn: sqlite3.Connection, dest_dir: Path, stem: str, label: str,
                        keep: int | None = None) -> Path:
    """Like ``snapshot`` but from an open connection (the caller holds that connection's lock)."""
    return _finish(conn, None, dest_dir, stem, label, keep)


def _copies(dest_dir: Path, stem: str, label: str) -> list[Path]:
    """Copies made by this module, oldest first. The name must match in full, timestamp included."""
    pattern = re.compile(re.escape(f"{stem}-{label}-") + r"\d{8}T\d{12}\.db")
    return sorted((p for p in dest_dir.glob(f"{stem}-{label}-*.db") if pattern.fullmatch(p.name)),
                  key=lambda p: p.name)


def has_fresh(dest_dir: Path, stem: str, label: str, max_age_hours: float) -> bool:
    """True if the newest copy of this DB is younger than ``max_age_hours``."""
    copies = _copies(Path(dest_dir), stem, label)
    return bool(copies) and copies[-1].stat().st_mtime > time.time() - max_age_hours * 3600


def rotate(dest_dir: Path, stem: str, label: str, keep: int) -> list[Path]:
    """Delete all but the newest ``keep`` copies of ``stem``/``label``. Returns deleted paths."""
    copies = _copies(dest_dir, stem, label)
    doomed = copies[:-keep] if keep > 0 else []
    for path in doomed:
        path.unlink(missing_ok=True)
    return doomed


def restore(backup_file: Path, target: Path) -> Path | None:
    """Put ``backup_file`` in place of ``target``. Stop the bot first.

    The new file is written and checked next to the target before anything is moved. The live file
    and its -wal/-shm are then moved aside, never deleted. Returns the moved-aside file, if any.
    """
    backup_file, target = Path(backup_file), Path(target)
    verify(backup_file)
    stamp = time.strftime(_TS_FORMAT, time.gmtime()) + f"{time.time_ns() // 1000 % 1_000_000:06d}"
    fresh = target.with_name(f"{target.name}.restoring")
    source = sqlite3.connect(f"file:{backup_file}?mode=ro", uri=True)
    try:
        _ensure_space(_db_size(source), target.parent)
        _copy(source, fresh)
        verify(fresh)
    except BaseException:
        _drop_temp(fresh)
        raise
    finally:
        source.close()
    old: Path | None = None
    if target.exists():
        old = target.with_name(f"{target.name}.replaced-{stamp}")
        for suffix in ("", "-wal", "-shm"):
            if Path(f"{target}{suffix}").exists():
                os.replace(f"{target}{suffix}", f"{old}{suffix}")
    os.replace(fresh, target)
    return old
