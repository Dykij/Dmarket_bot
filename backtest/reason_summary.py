"""Why candidates were rejected: counters collected from a backtest run."""

from __future__ import annotations

import logging
import re

from backtest.sleep_tracker import (  # noqa: F401
    SleepLoopGuardError,
    SleepTracker,
)
from backtest.stub_notifier import (
    StubNotifier,  # noqa: F401
)
from src.db.price_history import price_db

_BLOCK_PREFIX_RE = re.compile(r" @ \$-?\d+(?:\.\d+)?: ")

logger = logging.getLogger("BacktestEngine")


class _VelocityLogCounter(logging.Handler):
    """Count cycle skips caused by [VELOCITY] gate."""

    def __init__(self) -> None:
        super().__init__(level=logging.INFO)
        self.count: int = 0

    def emit(self, record: logging.LogRecord) -> None:
        msg = record.getMessage()
        if "[VELOCITY]" in msg and "Skipping" in msg:
            self.count += 1


class _SoftHaltLogCounter(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.WARNING)
        self.count: int = 0

    def emit(self, record: logging.LogRecord) -> None:
        msg = record.getMessage()
        if "SOFT HALT ACTIVE" in msg and "Rejecting BUY order" in msg:
            self.count += 1


def _collect_reason_summaries() -> tuple[dict[str, int], dict[str, int], dict[str, int]]:
    """Collect deterministic reason counts from decision_logs, missed_opportunities, risk_events."""
    dec_rows = price_db.state_conn.execute(
        "SELECT reason, COUNT(*) AS cnt FROM decision_logs "
        "WHERE decision = 'skip' GROUP BY reason ORDER BY cnt DESC, reason ASC"
    ).fetchall()
    decision_skip_reasons = {str(r["reason"]): int(r["cnt"]) for r in dec_rows}

    missed_rows = price_db.state_conn.execute(
        "SELECT reason FROM missed_opportunities"
    ).fetchall()
    missed_counts: dict[str, int] = {}
    for r in missed_rows:
        norm = re.sub(r"\s*\([^)]*\)$", "", str(r["reason"])).strip()
        missed_counts[norm] = missed_counts.get(norm, 0) + 1
    missed_opportunity_reasons = dict(
        sorted(missed_counts.items(), key=lambda kv: (-kv[1], kv[0]))
    )

    risk_rows = price_db.state_conn.execute(
        "SELECT event_type, COUNT(*) AS cnt FROM risk_events "
        "GROUP BY event_type ORDER BY cnt DESC, event_type ASC"
    ).fetchall()
    risk_event_types = {str(r["event_type"]): int(r["cnt"]) for r in risk_rows}

    return decision_skip_reasons, missed_opportunity_reasons, risk_event_types


def _collect_risk_block_reasons() -> dict[str, int]:
    """Count pre_trade_block risk_events by reason, numbers normalised to N.

    details look like "<title> @ $0.60: Soft-halt active (drawdown 11.6%); ..."
    (execution.py writes f"{title} @ ${price:.2f}: {reason}"); the reason is the text
    after the first " @ $<price>: ", so a ": " inside the title does not cut it, and
    all blocks of one kind collapse into one key (bt-v2 M0_43 had 12315 of them and
    no reason in the report).
    """
    rows = price_db.state_conn.execute(
        "SELECT details FROM risk_events WHERE event_type = 'pre_trade_block'"
    ).fetchall()
    counts: dict[str, int] = {}
    for r in rows:
        details = str(r["details"])
        m = _BLOCK_PREFIX_RE.search(details)
        reason = details[m.end():] if m else details
        norm = re.sub(r"\$?-?\d+(?:\.\d+)?", "N", reason).strip()
        counts[norm] = counts.get(norm, 0) + 1
    return dict(sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])))
