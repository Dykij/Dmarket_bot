"""Collected last-sales and fee schedules for the backtest, visible only from the time a bot could see them.

Files (written by src/collector/obi_collector.py, collector 1.3, one set per run):
  sales_<tag>.csv(.gz)  header name,date,price,type; date = unix seconds, price = dollars, type = Offer|Target
  fees_<tag>.json       {"fees": {"defaultFee": ..., "reducedFees": [...]}, "fees_error": "", ...}
  run_<tag>.json        end_utc, duration_s, exit_code, run_id, tag

Visibility rule (no look-ahead): a sale or a fee schedule becomes known at the END of the run that
collected it (run_*.json end_utc), which is later than the sale itself. A query at time T sees a sale
only if its date <= T and its run ended <= T. Overlapping runs repeat sales: a sale key
(name, date, price, type) is counted as the MAX number of copies seen in any single run, so two
identical sales inside one run stay two sales, and an overlap does not make a third one.
"""

from __future__ import annotations

import bisect
import csv
import gzip
import json
import math
import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

# Same mapping as src/api/dmarket_api_client/market.py (_TX_SIDE): Offer = buyer-initiated (+1).
TX_SIDE: dict[str, int] = {"Offer": 1, "Target": -1}

_RUN_ID_RE = re.compile(r"run(\d+)")


@dataclass(frozen=True)
class SaleRow:
    name: str
    date: int
    price: float
    tx: str


def parse_sales_rows(lines: Iterable[str]) -> tuple[list[SaleRow], int]:
    """Parse sales CSV lines. Returns (rows, number of rejected rows). The header line is not counted."""
    rows: list[SaleRow] = []
    bad = 0
    reader = csv.reader(lines)
    for fields in reader:
        if not fields or (fields[0] == "name" and len(fields) > 1 and fields[1] == "date"):
            continue
        if len(fields) != 4:
            bad += 1
            continue
        name, date_s, price_s, tx = fields
        try:
            date = int(date_s)
            price = float(price_s)
        except ValueError:
            bad += 1
            continue
        if date <= 0 or not math.isfinite(price) or price <= 0:
            bad += 1
            continue
        rows.append(SaleRow(name=name, date=date, price=price, tx=tx))
    return rows, bad


@dataclass(frozen=True)
class _Copy:
    date: int
    visible_at: int
    price: float
    tx: str


class CollectedSalesIndex:
    """Sales per title with the time each copy became known."""

    def __init__(self, copies_by_name: dict[str, list[_Copy]]) -> None:
        self._by_name = {k: sorted(v, key=lambda c: c.date) for k, v in copies_by_name.items()}

    def trades_for(self, name: str) -> list[tuple[float, float, str]]:
        """All deduplicated sales of `name` as (date, price, type), for market-history models (maker scheme)."""
        return [(float(c.date), c.price, c.tx) for c in self._by_name.get(name, [])]

    def sales_for(self, name: str, at: int, days: int = 30, limit: int = 20) -> list[dict[str, Any]]:
        """Sales of `name` that a bot at time `at` could see, newest first, in the bot's dict shape."""
        copies = self._by_name.get(name)
        if not copies:
            return []
        lower = at - days * 86400
        dates = [c.date for c in copies]
        hi = bisect.bisect_right(dates, at)  # date <= at
        out: list[dict[str, Any]] = []
        for c in reversed(copies[:hi]):
            if c.date < lower:
                break
            if c.visible_at > at:
                continue
            out.append({
                "price": c.price,
                "date": c.date,
                "timestamp": c.date,
                "side": TX_SIDE.get(c.tx),
            })
            if len(out) >= limit:
                break
        return out


def build_sales_index(
    runs: Iterable[tuple[int, str, list[SaleRow], dict[str, Any] | None]],
) -> CollectedSalesIndex:
    """runs: (run_end_ts, tag, sales rows of that run, fees payload or None), in any order."""
    seen: dict[tuple[str, int, float, str], int] = {}
    copies: dict[str, list[_Copy]] = {}
    for end_ts, _tag, rows, _fees in sorted(runs, key=lambda r: r[0]):
        per_run = Counter((r.name, r.date, r.price, r.tx) for r in rows)
        for key, n in per_run.items():
            already = seen.get(key, 0)
            if n > already:
                name, date, price, tx = key
                for _ in range(n - already):
                    copies.setdefault(name, []).append(_Copy(date=date, visible_at=end_ts, price=price, tx=tx))
                seen[key] = n
    return CollectedSalesIndex(copies)


class FeesTimeline:
    """Fee payloads by the time they became known (run end). `at(T)` is the latest one known at T."""

    def __init__(self, entries: Iterable[tuple[int, dict[str, Any]]]) -> None:
        self._entries = sorted(entries, key=lambda e: e[0])
        self._times = [e[0] for e in self._entries]

    def at(self, ts: int) -> dict[str, Any] | None:
        i = bisect.bisect_right(self._times, ts)
        if i == 0:
            return None
        return self._entries[i - 1][1]


def _epoch(text: str) -> int:
    return int(datetime.fromisoformat(text).timestamp())


def _read_sales_file(path_gz: Path, path_plain: Path) -> list[str] | None:
    if path_gz.exists():
        with gzip.open(path_gz, "rt", encoding="utf-8") as f:
            return f.read().splitlines()
    if path_plain.exists():
        return path_plain.read_text(encoding="utf-8").splitlines()
    return None


def load_collected_dir(
    root: Path,
    min_run_id: int,
    min_duration_s: float = 20700.0,  # 345 min: the regular collector run; shorter runs are pilots
    visibility: str = "end",
) -> tuple[CollectedSalesIndex, FeesTimeline, dict[str, int]]:
    """Read every run under `root` (files only, no network). Returns index, fees timeline and counters.

    visibility "end" (main): known when the run that collected it ended. "start" (sensitivity): known
    when that run started; a sale is still never visible before its own date.
    """
    if visibility not in ("end", "start"):
        raise ValueError(f"visibility must be 'end' or 'start', not {visibility!r}")
    stats = Counter()
    runs: list[tuple[int, str, list[SaleRow], dict[str, Any] | None]] = []
    fees_entries: list[tuple[int, dict[str, Any]]] = []
    for run_json in sorted(root.rglob("run_*.json")):
        meta = json.loads(run_json.read_text(encoding="utf-8"))
        run_id = int(meta["run_id"])
        if run_id < min_run_id:
            stats["runs_before_window"] += 1
            continue
        if meta.get("exit_code") != 0:
            stats["runs_failed"] += 1
            continue
        if float(meta.get("duration_s", 0)) < min_duration_s:
            stats["runs_skipped_short"] += 1
            continue
        tag = meta["tag"]
        known_at = _epoch(meta[f"{visibility}_utc"])
        folder = run_json.parent
        lines = _read_sales_file(folder / f"sales_{tag}.csv.gz", folder / f"sales_{tag}.csv")
        if lines is None:
            stats["runs_missing_sales"] += 1
            rows: list[SaleRow] = []
        else:
            rows, bad = parse_sales_rows(lines)
            stats["sales_rejected_rows"] += bad
        fees_path = folder / f"fees_{tag}.json"
        fees_payload = None
        if fees_path.exists():
            fees_doc = json.loads(fees_path.read_text(encoding="utf-8"))
            if not fees_doc.get("fees_error") and isinstance(fees_doc.get("fees"), dict):
                fees_payload = fees_doc["fees"]
                fees_entries.append((known_at, fees_payload))
            else:
                stats["fees_unusable"] += 1
        else:
            stats["fees_missing"] += 1
        runs.append((known_at, tag, rows, fees_payload))
        stats["runs_used"] += 1
        stats["sales_rows_read"] += len(rows)
    return build_sales_index(runs), FeesTimeline(fees_entries), dict(stats)
