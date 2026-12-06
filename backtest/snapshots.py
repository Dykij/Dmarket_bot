"""Snapshot loader, episode tracker, and dataset identification for backtest v2."""

from __future__ import annotations

import csv
import gzip
import hashlib
import io
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from backtest.fake_client import TickQuote

DEFAULT_MIN_RUN_ID = 37779348705
DEFAULT_WINDOW_START_TS = 1791463800
DEFAULT_WINDOW_END_TS = 1795092600

_RUN_ID_RE = re.compile(r"(?:snap|ticks)_run(\d+)(?:-[^.]+)?\.csv(?:\.gz)?$")


@dataclass(frozen=True)
class DatasetIdentity:
    """Deterministic identity of a snapshot dataset in a git commit."""

    commit: str
    tree_hash: str
    paths: list[str]
    paths_sha256: str


@dataclass(frozen=True)
class RawQuote:
    """Raw parsed quote from a snapshot CSV row before episode assignment."""

    tick_ts: int
    title: str
    best_ask: float
    best_bid: float
    ask_count: int
    bid_count: int


def extract_run_id(filename: str) -> int | None:
    """Extract numeric run_id from snap_run<id>*.csv.gz or ticks_run<id>*.csv.gz."""
    m = _RUN_ID_RE.search(Path(filename).name)
    return int(m.group(1)) if m else None


def is_valid_quote(best_ask: float, best_bid: float) -> bool:
    """Valid exit tick for a title: bid > 0, ask > 0, ask >= bid (O3)."""
    return best_bid > 0.0 and best_ask > 0.0 and best_ask >= best_bid


def is_valid_offer_quote(best_ask: float) -> bool:
    """O3: offer exists on any tick with best_ask > 0 (including inverted ask < bid)."""
    return best_ask > 0.0


def identify_git_dataset(
    commit: str,
    subdir: str = "snapshots",
    repo_root: Path | None = None,
) -> DatasetIdentity:
    """Identify a git snapshot dataset by tree hash and sorted paths (no file reads)."""
    cwd = str(repo_root) if repo_root else None
    tree_hash = subprocess.check_output(
        ["/usr/bin/git", "rev-parse", f"{commit}:{subdir}"],
        cwd=cwd,
        text=True,
    ).strip()
    raw_paths = subprocess.check_output(
        ["/usr/bin/git", "ls-tree", "-r", "--name-only", commit, "--", subdir],
        cwd=cwd,
        text=True,
    )
    paths = sorted(line.strip() for line in raw_paths.splitlines() if line.strip())
    paths_sha256 = hashlib.sha256("\n".join(paths).encode("utf-8")).hexdigest()
    return DatasetIdentity(
        commit=commit,
        tree_hash=tree_hash,
        paths=paths,
        paths_sha256=paths_sha256,
    )


def _open_csv_text(raw_bytes: bytes, is_gz: bool) -> io.StringIO:
    text = gzip.decompress(raw_bytes).decode("utf-8") if is_gz else raw_bytes.decode("utf-8")
    return io.StringIO(text)


def _parse_excluded_ticks(files: Iterable[tuple[str, bytes]]) -> set[int]:
    """Collect tick_ts marked as partial or fail in ticks_*.csv(.gz)."""
    excluded: set[int] = set()
    for name, raw_bytes in files:
        if "ticks_" not in Path(name).name:
            continue
        buf = _open_csv_text(raw_bytes, name.endswith(".gz"))
        reader = csv.DictReader(buf)
        for row in reader:
            status = (row.get("status") or "").strip().lower()
            if status and status != "ok":
                ts_str = (row.get("tick_ts") or "").strip()
                if ts_str:
                    excluded.add(int(float(ts_str)))
    return excluded


def _build_ticks_from_files(
    snap_files: list[tuple[str, bytes]],
    tick_meta_files: list[tuple[str, bytes]],
    min_run_id: int = DEFAULT_MIN_RUN_ID,
    start_ts: int | None = None,
    end_ts: int | None = None,
) -> list[tuple[int, dict[str, TickQuote]]]:
    """Parse snapshots, filter partial ticks and window, and assign offerId episodes."""
    excluded_ts = _parse_excluded_ticks(tick_meta_files)

    by_tick: dict[int, dict[str, RawQuote]] = {}
    for name, raw_bytes in sorted(snap_files, key=lambda x: x[0]):
        run_id = extract_run_id(name)
        if run_id is not None and run_id < min_run_id:
            continue
        buf = _open_csv_text(raw_bytes, name.endswith(".gz"))
        reader = csv.DictReader(buf)
        for row in reader:
            tick_ts = int(float(row["tick_ts"]))
            if tick_ts in excluded_ts:
                continue
            if start_ts is not None and tick_ts < start_ts:
                continue
            if end_ts is not None and tick_ts > end_ts:
                continue
            title = row["name"].strip()
            best_ask = float(row["best_ask"])
            best_bid = float(row["best_bid"])
            if not is_valid_offer_quote(best_ask):
                continue
            ask_count = int(float(row.get("ask_count", 0) or 0))
            bid_count = int(float(row.get("bid_count", 0) or 0))
            tick_map = by_tick.setdefault(tick_ts, {})
            tick_map[title] = RawQuote(
                tick_ts=tick_ts,
                title=title,
                best_ask=best_ask,
                best_bid=best_bid,
                ask_count=ask_count,
                bid_count=bid_count,
            )

    # Assign episodes per title across chronological valid ticks (D9=A):
    # n increments when best_ask changes between consecutive valid ticks of title.
    episode_num: dict[str, int] = {}
    episode_ask: dict[str, float] = {}
    episode_created_at: dict[str, int] = {}

    timeline: list[tuple[int, dict[str, TickQuote]]] = []
    for tick_ts in sorted(by_tick.keys()):
        quotes: dict[str, TickQuote] = {}
        for title, rq in by_tick[tick_ts].items():
            prev_ask = episode_ask.get(title)
            if prev_ask is None or rq.best_ask != prev_ask:
                n = episode_num.get(title, 0) + 1
                episode_num[title] = n
                episode_ask[title] = rq.best_ask
                episode_created_at[title] = tick_ts
            else:
                n = episode_num[title]
            quotes[title] = TickQuote(
                title=title,
                best_ask=rq.best_ask,
                best_bid=rq.best_bid,
                ask_count=rq.ask_count,
                bid_count=rq.bid_count,
                offer_id=f"{title}#{n}",
                created_at=episode_created_at[title],
            )
        timeline.append((tick_ts, quotes))

    return timeline


def load_snapshots_from_dir(
    data_dir: Path,
    min_run_id: int = DEFAULT_MIN_RUN_ID,
    start_ts: int | None = None,
    end_ts: int | None = None,
) -> list[tuple[int, dict[str, TickQuote]]]:
    """Load snapshot timeline from a directory of snap_*.csv(.gz) and ticks_*.csv(.gz)."""
    snap_files: list[tuple[str, bytes]] = []
    tick_meta_files: list[tuple[str, bytes]] = []
    for path in sorted(data_dir.rglob("*.csv*")):
        if not path.is_file():
            continue
        fname = path.name
        if fname.startswith("snap_"):
            snap_files.append((str(path), path.read_bytes()))
        elif fname.startswith("ticks_"):
            tick_meta_files.append((str(path), path.read_bytes()))
    return _build_ticks_from_files(
        snap_files=snap_files,
        tick_meta_files=tick_meta_files,
        min_run_id=min_run_id,
        start_ts=start_ts,
        end_ts=end_ts,
    )


def load_snapshots_from_git(
    commit: str,
    subdir: str = "snapshots",
    min_run_id: int = DEFAULT_MIN_RUN_ID,
    start_ts: int | None = DEFAULT_WINDOW_START_TS,
    end_ts: int | None = DEFAULT_WINDOW_END_TS,
    repo_root: Path | None = None,
) -> list[tuple[int, dict[str, TickQuote]]]:
    """Load snapshot timeline directly from a git commit without checkout."""
    cwd = str(repo_root) if repo_root else None
    identity = identify_git_dataset(commit=commit, subdir=subdir, repo_root=repo_root)
    snap_files: list[tuple[str, bytes]] = []
    tick_meta_files: list[tuple[str, bytes]] = []
    for rel_path in identity.paths:
        fname = Path(rel_path).name
        if not (fname.startswith("snap_") or fname.startswith("ticks_")):
            continue
        run_id = extract_run_id(fname)
        if run_id is not None and run_id < min_run_id:
            continue
        raw_bytes = subprocess.check_output(
            ["/usr/bin/git", "show", f"{commit}:{rel_path}"],
            cwd=cwd,
        )
        if fname.startswith("snap_"):
            snap_files.append((rel_path, raw_bytes))
        elif fname.startswith("ticks_"):
            tick_meta_files.append((rel_path, raw_bytes))
    return _build_ticks_from_files(
        snap_files=snap_files,
        tick_meta_files=tick_meta_files,
        min_run_id=min_run_id,
        start_ts=start_ts,
        end_ts=end_ts,
    )
