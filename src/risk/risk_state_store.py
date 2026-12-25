"""Saving the risk state to SQLite and restoring it after a restart."""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger("RiskManager")


class _RiskStateStoreMixin:
    """Persistence of the risk state."""

    # Set by RiskManager.__init__
    _today: str
    _daily_blocked: int
    _halts_today: dict[str, str]
    _current_date: Any
    _peak_equity: Any  # a property of RiskManager
    _equity_peaks: dict[frozenset[int], float]
    _open_buys: frozenset[int]
    _last_reading: tuple[frozenset[int], float] | None
    _external: float | None
    _rises: dict[int, tuple[float, float]]
    # True: the saved state could not be read. Buys are blocked and nothing is saved over it.
    _state_restore_failed: bool = False

    # ----------------------------------------------------------------
    # State Persistence (survives restarts for 24/7 operation)
    # ----------------------------------------------------------------
    def save_state_to_db(self) -> None:
        """Persist critical risk state to SQLite scanning_state table.
        Call periodically (e.g. every cycle) to survive unexpected restarts."""
        if self._state_restore_failed:
            # Once per cycle: read it again (the DB may have been locked) instead of overwriting
            # the peak, wins and losses with zeros
            self.restore_state_from_db()
            return
        try:
            import json

            from src.db.price_history import price_db
            state = {
                "peak_equity": self._peak_equity,
                "equity_peaks": [[sorted(buys), value] for buys, value in self._equity_peaks.items()],
                "open_buys": sorted(self._open_buys),
                "last_reading": self._last_reading and [sorted(self._last_reading[0]), self._last_reading[1]],
                "external_money": self._external,
                "rises": [[row_id, *rise] for row_id, rise in self._rises.items()],
                "current_equity": self._current_equity,
                "daily_realized_pnl": self._daily_realized_pnl,
                "daily_trade_count": self._daily_trade_count,
                "daily_blocked": self._daily_blocked,
                "halts_today": self._halts_today,
                "drawdown_freeze_active": self._drawdown_freeze_active,
                "max_drawdown_seen": self._max_drawdown_seen,
                "total_wins": self._total_wins,
                "total_losses": self._total_losses,
                "avg_win_usd": self._avg_win_usd,
                "avg_loss_usd": self._avg_loss_usd,
                "consecutive_losses": self._consecutive_losses,
                "today": self._today,
                "soft_halt_active": self._soft_halt_active,
            }
            price_db.save_state("risk_manager_state", json.dumps(state))
        except Exception as e:
            # After a restart the daily loss limit would count from an old number
            logger.error(f"[RiskManager] save_state_to_db failed: {type(e).__name__}: {e}")

    def restore_state_from_db(self) -> None:
        """Restore critical risk state from SQLite after restart."""
        try:
            import json

            from src.db.price_history import price_db
            raw = price_db.get_state("risk_manager_state")
            state = json.loads(raw) if raw else None
            if self._state_restore_failed:  # a repeated attempt has read it: leave the safe mode
                self._state_restore_failed = False
                self._drawdown_freeze_active = False
                self._soft_halt_active = False
            if state is None:
                return
            # Only restore if same day — otherwise daily counters should reset
            today = self._current_date()
            saved_today = state.get("today", "")
            if saved_today == today:
                self._daily_realized_pnl = state.get("daily_realized_pnl", 0.0)
                self._daily_trade_count = state.get("daily_trade_count", 0)
                # Added, not replaced: a repeated read must keep what the safe mode has collected
                self._daily_blocked += state.get("daily_blocked", 0)
                self._halts_today = state.get("halts_today", {}) | self._halts_today
                self._consecutive_losses = state.get("consecutive_losses", 0)
                self._soft_halt_active = state.get("soft_halt_active", False)
                logger.info(
                    f"[RiskManager] Restored daily state: PnL=${self._daily_realized_pnl:+.2f}, "
                    f"trades={self._daily_trade_count}, consecutive_losses={self._consecutive_losses}"
                )
            else:
                logger.info(
                    f"[RiskManager] Saved state from {saved_today}, today is {today} — daily counters reset"
                )
            # Always restore cross-day state (peak equity, drawdown freeze, Kelly)
            self._peak_equity = state.get("peak_equity", self._peak_equity)
            if state.get("equity_peaks"):  # absent in a state saved before 2026-12-24
                self._equity_peaks = {frozenset(buys): value for buys, value in state["equity_peaks"]}
            self._open_buys = frozenset(state.get("open_buys", ()))
            last = state.get("last_reading")
            self._last_reading = (frozenset(last[0]), last[1]) if last else None
            self._external = state.get("external_money")
            self._rises = {row_id: (low, rise) for row_id, low, rise in state.get("rises", ())}
            self._current_equity = state.get("current_equity", self._current_equity)
            self._drawdown_freeze_active = state.get("drawdown_freeze_active", False)
            self._max_drawdown_seen = state.get("max_drawdown_seen", self._max_drawdown_seen)
            self._total_wins = state.get("total_wins", 0)
            self._total_losses = state.get("total_losses", 0)
            self._avg_win_usd = state.get("avg_win_usd", 0.0)
            self._avg_loss_usd = state.get("avg_loss_usd", 0.0)
            # Recompute drawdown from restored peak
            if self._peak_equity > 0:
                dd = (self._peak_equity - self._current_equity) / self._peak_equity
                self._current_drawdown_pct = max(0.0, dd) * 100.0
            logger.info(
                f"[RiskManager] Restored: peak=${self._peak_equity:.2f}, "
                f"drawdown={self._current_drawdown_pct:.1f}%, "
                f"freeze={self._drawdown_freeze_active}, "
                f"wins={self._total_wins}/losses={self._total_losses}"
            )
        except Exception as e:
            # P1-22: State restore failure → activate safe mode to prevent trading without risk limits
            logger.error(f"[RiskManager] CRITICAL: restore_state_from_db failed: {e}", exc_info=True)
            self._state_restore_failed = True
            self._drawdown_freeze_active = True
            self._soft_halt_active = True
            logger.error(
                "[RiskManager] SAFE MODE: no buys until the saved risk state can be read "
                "(key 'risk_manager_state' of the state DB)"
            )
