"""
risk_manager.py — Central risk orchestrator (v12.5).

Wraps the existing risk modules (liquidity_manager, security_auditor,
trade_gate, dynamic_manager, plus NEW daily_loss / drawdown / trade_count
checks) into a single pre-trade check that the hot path calls before
each buy.

The goal: make it impossible to accidentally lose more than X% in a
day, more than Y trades, or buy outside the safe price range — without
needing to thread 5 different checks through the code.

Public API:
    risk = RiskManager(client=api_client)
    state = risk.pre_trade_check(...)
    if not state.allowed:
        # block the trade
    risk.record_trade_outcome(...)  # after buy/sell completes
    state = risk.get_state()  # for /status, daily briefing
"""

from __future__ import annotations

import logging
import math
import os
from collections.abc import Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from src.config import Config
from src.risk.risk_state_store import (
    _RiskStateStoreMixin,
)
from src.utils import clock

if TYPE_CHECKING:
    # Forward reference: pump_detector is injected at runtime by
    # SnipingLoop.__init__ to avoid the circular import (pump_detector
    # imports nothing from risk_manager, but risk_manager would re-import
    # pump_detector's type for annotations, which is the kind of edge
    # that gets you into trouble during test setup).
    from src.risk.pump_detector import PumpDetector

logger = logging.getLogger("RiskManager")


def _get_drawdown_freeze_threshold() -> float:
    """Read drawdown freeze threshold from Config (module-level, no hot import)."""
    from src.config import Config
    raw = float(Config.DRAWDOWN_FREEZE_THRESHOLD)
    return raw * 100.0 if raw < 1.0 else raw


def _is_drawdown_freeze_enabled() -> bool:
    """Read drawdown freeze enabled flag from Config (module-level, no hot import)."""
    from src.config import Config
    return Config.DRAWDOWN_FREEZE_ENABLED


@dataclass
class RiskState:
    """Snapshot of the current risk posture (for /status and briefings).

    *_pct fields are in percent. max_drawdown_pct is the largest drawdown seen; in RiskManager
    the same name is the limit.
    """
    daily_loss_usd: float = 0.0  # deprecated — use daily_realized_pnl
    daily_realized_pnl: float = 0.0  # can be positive (profit) or negative (loss)
    daily_loss_limit_usd: float = 0.0
    daily_trade_count: int = 0
    daily_trade_limit: int = 0
    max_drawdown_pct: float = 0.0
    current_drawdown_pct: float = 0.0
    soft_halt_active: bool = False
    daily_halt_active: bool = False
    peak_equity_usd: float = 0.0
    current_equity_usd: float = 0.0
    last_reset_date: str = ""
    blocked_count_today: int = 0
    passed_count_today: int = 0
    # v14.4: Kelly Criterion inputs
    win_rate: float = 0.55
    win_loss_ratio: float = 1.5
    total_wins: int = 0
    total_losses: int = 0
    drawdown_freeze_active: bool = False
    consecutive_losses: int = 0


@dataclass
class PreTradeCheck:
    """Result of a pre-trade risk check."""
    allowed: bool
    reason: str = ""
    adjusted_size_usd: float | None = None  # if non-None, override proposed size
    triggered_halt: bool = False  # True if this check tripped a kill-switch


@dataclass(frozen=True)
class BuyHalt:
    """Why no item can be bought now (the texts are shown to the owner)."""
    kind: str
    text: str
    until: str = ""  # when it ends, if that is known
    is_limit: bool = False  # used-up money or room: comes and goes with ordinary trades, no alert

    @property
    def full_text(self) -> str:
        return f"{self.text}, {self.until}" if self.until else self.text


@dataclass(frozen=True)
class DaySummary:
    """Counters of a finished UTC day, taken before they are reset."""
    date: str
    realized_pnl: float
    trade_count: int
    blocked_count: int
    halts: tuple[str, ...]  # texts of the halts seen during the day


class RiskManager(_RiskStateStoreMixin):
    """
    Centralized risk manager.

    Responsibilities:
    1. Daily loss limit (configurable, default $10)
    2. Daily trade count limit (configurable, default 200)
    3. Max drawdown tracking (kill switch at 15%)
    4. Pre-trade validation (price, balance, sanity)
    5. Soft-halt on cascading losses
    6. Secret-leak scanning on log lines (delegated to SecurityAuditor)
    """

    def __init__(
        self,
        daily_loss_limit_usd: float | None = None,
        daily_trade_limit: int | None = None,
        max_drawdown_pct: float = 15.0,
        soft_halt_drawdown_pct: float = 5.0,
        initial_equity_usd: float = 0.0,
        pump_detector: PumpDetector | None = None,
    ) -> None:
        # Read limits from env (with defaults)
        self.daily_loss_limit_usd = daily_loss_limit_usd if daily_loss_limit_usd is not None else float(
            os.getenv("MAX_DAILY_LOSS_USD", "10.00")
        )
        self.daily_trade_limit = daily_trade_limit if daily_trade_limit is not None else int(
            Config.MAX_DAILY_TRADES
        )
        self.max_drawdown_pct = max_drawdown_pct
        self.soft_halt_drawdown_pct = soft_halt_drawdown_pct

        # v12.6: Optional pump detector (block buys on suspected FOMO spikes)
        # The detector is injected by SnipingLoop.__init__ to avoid
        # circular imports. If absent, the pump check is a no-op.
        self.pump_detector = pump_detector

        # State
        self._today: str = self._current_date()
        self._daily_realized_pnl: float = 0.0
        self._daily_trade_count: int = 0
        self._daily_blocked: int = 0
        self._daily_passed: int = 0

        # Drawdown tracking
        # The highest equity seen for each set of bought rows (ids) that could still be cancelled,
        # see track_open_buys. The peak is the highest of them.
        self._equity_peaks: dict[frozenset[int], float] = {frozenset(): initial_equity_usd}
        self._open_buys: frozenset[int] = frozenset()
        # The last equity read at the end of a cycle that had checked the sales, see settle_equity
        self._last_reading: tuple[frozenset[int], float] | None = None
        # Money the bot cannot explain with its own trades, and for each open buy the lowest value of
        # it since the buy or its last confirmation, with the largest rise from there: maybe a refund
        self._external: float | None = None
        self._rises: dict[int, tuple[float, float]] = {}
        self._current_equity: float = initial_equity_usd
        self._current_drawdown_pct: float = 0.0
        self._max_drawdown_seen: float = 0.0

        # v14.4: Kelly Criterion tracking (total wins/losses for win rate)
        self._total_wins: int = 0
        self._total_losses: int = 0
        self._avg_win_usd: float = 0.0
        self._avg_loss_usd: float = 0.0
        self._drawdown_freeze_active: bool = False
        self._consecutive_losses: int = 0
        self._max_consecutive_losses: int = 0
        self._last_proposed_size: float = 0.0

        # Trade history for the day (for /status)
        self._trades_today: list[dict[str, Any]] = []

        self._soft_halt_active: bool = False

        # For the briefing: it is sent at 00:00 UTC, when the counters are already reset
        self._halts_today: dict[str, str] = {}
        self.previous_day: DaySummary | None = None

        # Restore persisted state from SQLite (survives restarts for 24/7 ops)
        self.restore_state_from_db()

    def attach_pump_detector(self, pump_detector: PumpDetector) -> None:
        """
        Late-bind the pump detector. Called from SnipingLoop.__init__
        after both objects are constructed (avoids circular imports).
        """
        self.pump_detector = pump_detector

    # ----------------------------------------------------------------
    # Public API
    # ----------------------------------------------------------------
    def pre_trade_check(
        self,
        proposed_size_usd: float,
        current_equity_usd: float,
        game_id: str = "a8db",
        item_title: str = "",
        current_position_count: int = 0,
        available_cash_usd: float | None = None,
        best_bid: float = 0.0,
        best_ask: float = 0.0,
    ) -> PreTradeCheck:
        """
        Pre-trade risk check. Returns PreTradeCheck with .allowed.

        ``current_equity_usd`` is total equity (cash + open inventory) and drives the
        drawdown checks. ``available_cash_usd``, when given, is spendable cash already
        net of ``BALANCE_RESERVE_USD`` and is used as-is by the balance gate; when it
        is None the gate falls back to ``current_equity_usd - BALANCE_RESERVE_USD``.
        Passing reserve-reduced cash as equity made the reserve itself look like a
        drawdown (bt-v2 M0_43: (43-38)/43 = 11.6% >= soft halt 5%, every buy blocked).

        ``best_bid`` and ``best_ask`` only feed the liquidity cost log line (LVaR AUDIT).

        Order of checks (cheapest first):
        1. New day? Reset counters.
        2. Pump-detector blacklist check (item-specific, blocks FOMO buys).
        3. Daily trade count limit.
        4. Daily loss limit.
        5. Concurrent positions cap (v12.8).
        6. Drawdown → soft halt (only blocks BUYs, not SELLs)
        7. Hard drawdown → block everything.
        8. Equity track peak (for max drawdown calc).
        """
        self._maybe_roll_day()
        self._update_equity(current_equity_usd)

        # 0. The saved state could not be read: the drawdown peak and today's loss are unknown.
        # The flags alone did not block anything, the checks below reset them.
        if self._state_restore_failed:
            self._daily_blocked += 1
            return PreTradeCheck(
                allowed=False,
                reason="Safe mode: the saved risk state could not be read",
                triggered_halt=True,
            )

        # 1. Pump-detector blacklist check (v12.6)
        if self.pump_detector is not None and item_title:
            if self.pump_detector.is_blacklisted(item_title):
                self._daily_blocked += 1
                return PreTradeCheck(
                    allowed=False,
                    reason=(
                        f"Pump-blacklisted: {item_title} (price spike detected, "
                        f"buys blocked for 24h)"
                    ),
                    triggered_halt=False,
                )

        # 2. Daily trade count
        if self._daily_trade_count >= self.daily_trade_limit:
            self._daily_blocked += 1
            return PreTradeCheck(
                allowed=False,
                reason=(
                    f"Daily trade count limit reached: "
                    f"{self._daily_trade_count}/{self.daily_trade_limit}"
                ),
                triggered_halt=False,  # Cap, not a halt — auto-resets next day
            )

        # 3. Daily loss limit
        if self._daily_realized_pnl <= -self.daily_loss_limit_usd:
            self._daily_blocked += 1
            return PreTradeCheck(
                allowed=False,
                reason=(
                    f"Daily loss limit hit: ${-self._daily_realized_pnl:.2f} >= "
                    f"${self.daily_loss_limit_usd:.2f}"
                ),
                triggered_halt=True,
            )

        # 4. Concurrent positions cap (v12.8)
        max_positions = int(os.getenv("MAX_CONCURRENT_POSITIONS", "50"))
        if current_position_count >= max_positions:
            self._daily_blocked += 1
            return PreTradeCheck(
                allowed=False,
                reason=(
                    f"Concurrent positions cap reached: "
                    f"{current_position_count}/{max_positions}"
                ),
                triggered_halt=True,
            )

        # 4.2. Balance gate — ensure proposed trade fits within available equity
        if proposed_size_usd > 0:
            if current_equity_usd <= 0:
                self._daily_blocked += 1
                return PreTradeCheck(
                    allowed=False,
                    reason=f"Zero or negative equity: ${current_equity_usd:.2f} — cannot trade",
                )
            if available_cash_usd is not None:
                effective_balance = available_cash_usd
            else:
                effective_balance = current_equity_usd - float(getattr(Config, "BALANCE_RESERVE_USD", 0.0))
            if proposed_size_usd > effective_balance:
                self._daily_blocked += 1
                return PreTradeCheck(
                    allowed=False,
                    reason=(
                        f"Insufficient balance: ${proposed_size_usd:.2f} > "
                        f"${effective_balance:.2f} available "
                        f"(equity ${current_equity_usd:.2f} - reserve)"
                    ),
                )

        # 4.5. v14.7: Consecutive loss streak — hard block after 3+ losses
        if self._consecutive_losses >= 3 and proposed_size_usd > 0:
            self._daily_blocked += 1
            return PreTradeCheck(
                allowed=False,
                reason=(
                    f"Consecutive loss streak ({self._consecutive_losses}); "
                    f"treated as hard block for indivisible assets"
                ),
            )

        # Track actual proposed size after all reductions
        self._last_proposed_size = proposed_size_usd

        # 5. v14.4: Drawdown-aware spending freeze (must come BEFORE hard kill-switch)
        freeze_threshold_pct = _get_drawdown_freeze_threshold()
        if _is_drawdown_freeze_enabled() and self._current_drawdown_pct >= freeze_threshold_pct:
            if proposed_size_usd > 0:
                self._drawdown_freeze_active = True
                self._daily_blocked += 1
                return PreTradeCheck(
                    allowed=False,
                    reason=(
                        f"Drawdown freeze: {self._current_drawdown_pct:.1f}% >= "
                        f"{freeze_threshold_pct:.1f}%. Sells only until recovery."
                    ),
                    triggered_halt=True,
                )
        else:
            self._drawdown_freeze_active = False

        # 6. Hard drawdown kill switch
        if self._current_drawdown_pct >= self.max_drawdown_pct:
            self._daily_blocked += 1
            return PreTradeCheck(
                allowed=False,
                reason=(
                    f"Max drawdown hit: {self._current_drawdown_pct:.1f}% >= "
                    f"{self.max_drawdown_pct:.1f}%"
                ),
                triggered_halt=True,
            )

        # 7. Soft halt — hard block for indivisible assets at 5%+ drawdown
        if self._current_drawdown_pct >= self.soft_halt_drawdown_pct:
            self._soft_halt_active = True
            self._daily_blocked += 1
            return PreTradeCheck(
                allowed=False,
                reason=(
                    f"Soft-halt active (drawdown {self._current_drawdown_pct:.1f}%); "
                    f"treated as hard block for indivisible assets"
                ),
            )

        # 7.9. LVaR diagnostic logging (AUDIT MODE — does NOT block trades)
        # Logs what Liquidity-Adjusted VaR would be for this position.
        # LVaR = VaR + 0.5 * spread * position_size
        # Source: Bangia et al. (1999) "Models of Market Risk: Exogenous Liquidity Risk"
        if best_ask > best_bid > 0 and proposed_size_usd > 0:
            spread_pct = (best_ask - best_bid) / best_ask
            liquidity_cost = 0.5 * spread_pct * proposed_size_usd
            var_estimate = proposed_size_usd * 0.10  # 10% VaR assumption
            lvar = var_estimate + liquidity_cost
            logger.info(
                f"[LVaR AUDIT] {item_title}: "
                f"position=${proposed_size_usd:.2f}, "
                f"spread={spread_pct * 100:.1f}%, "
                f"liquidity_cost=${liquidity_cost:.4f}, "
                f"VaR=${var_estimate:.2f}, "
                f"LVaR=${lvar:.2f} ({lvar / proposed_size_usd * 100:.1f}%)"
            )

        # 8. No halt
        self._soft_halt_active = False
        self._daily_passed += 1
        return PreTradeCheck(
            allowed=True,
            reason="OK",
            adjusted_size_usd=proposed_size_usd,
        )

    def record_trade_outcome(
        self,
        pnl_usd: float,
        trade_type: str = "buy",  # 'buy' (cost, negative PnL) or 'sell' (revenue, positive PnL)
        item_title: str = "",
    ) -> None:
        """
        Record a trade outcome for daily stats.

        `pnl_usd` should be the realized PnL (sell - buy - fees) for sells.
        Buy operations are an asset exchange and do not count as a realized loss.
        """
        self._maybe_roll_day()
        self._daily_trade_count += 1
        if trade_type != "buy":
            self._daily_realized_pnl += pnl_usd
        self._trades_today.append({
            "type": trade_type,
            "title": item_title,
            "pnl_usd": pnl_usd,
            "ts": clock.now_ts(),
        })
        # v14.4: Track wins/losses for Kelly Criterion
        if trade_type == "sell" and pnl_usd != 0:
            # Track total sell trades for statistics (win + loss = total sells)
            pass  # total tracked via _total_wins + _total_losses in get_state()
            if pnl_usd > 0:
                self._total_wins += 1
                self._avg_win_usd = (self._avg_win_usd * (self._total_wins - 1) + pnl_usd) / self._total_wins
                self._consecutive_losses = 0
            else:
                self._total_losses += 1
                abs_loss = abs(pnl_usd)
                self._avg_loss_usd = (self._avg_loss_usd * (self._total_losses - 1) + abs_loss) / self._total_losses
                self._consecutive_losses += 1
                self._max_consecutive_losses = max(self._max_consecutive_losses, self._consecutive_losses)

    def undo_sale_statistics(self, pnl_usd: float) -> None:
        """The sale was reverted: take it out of the win rate and the average win or loss (Kelly).

        The daily PnL is corrected by the caller, the loss streak is left as it is.
        """
        if pnl_usd > 0 and self._total_wins > 0:
            total = self._avg_win_usd * self._total_wins - pnl_usd
            self._total_wins -= 1
            self._avg_win_usd = max(0.0, total / self._total_wins) if self._total_wins else 0.0
        elif pnl_usd < 0 and self._total_losses > 0:
            total = self._avg_loss_usd * self._total_losses + pnl_usd
            self._total_losses -= 1
            self._avg_loss_usd = max(0.0, total / self._total_losses) if self._total_losses else 0.0

    def buy_halt(self) -> BuyHalt | None:
        """The reason why pre_trade_check refuses every buy now, None when it does not.

        Only for display. Same conditions and order as pre_trade_check, without the ones that
        depend on the item or its price; tests/risk/test_buy_halt.py compares the two.
        The limits outside of RiskManager are added by _SchedulerMixin.buy_halt.
        """
        self._maybe_roll_day()
        halt = self._current_halt()
        if halt is not None:
            self.note_halt(halt)
        return halt

    def note_halt(self, halt: BuyHalt) -> None:
        """Remember the halt for the briefing of the day."""
        self._halts_today[halt.kind] = halt.text

    def _current_halt(self) -> BuyHalt | None:
        if self._state_restore_failed:
            return BuyHalt("safe_mode", "не удалось прочитать сохранённые данные о риске")
        if self._daily_trade_count >= self.daily_trade_limit:
            return BuyHalt(
                "trade_count",
                f"дневной лимит сделок {self._daily_trade_count} из {self.daily_trade_limit}",
                "снимется в 00:00 UTC",
            )
        if self._daily_realized_pnl <= -self.daily_loss_limit_usd:
            return BuyHalt(
                "daily_loss",
                f"убыток за день ${-self._daily_realized_pnl:.2f} при лимите "
                f"${self.daily_loss_limit_usd:.2f}",
                "снимется не позже 00:00 UTC",
            )
        if self._consecutive_losses >= 3:
            return BuyHalt(
                "loss_streak",
                f"убыточных продаж подряд: {self._consecutive_losses}",
                "снимется не позже 00:00 UTC",
            )
        drawdown = self._current_drawdown_pct
        freeze_pct = _get_drawdown_freeze_threshold()
        if _is_drawdown_freeze_enabled() and drawdown >= freeze_pct:
            return BuyHalt("drawdown_freeze", f"заморозка: просадка {drawdown:.1f}% при пороге {freeze_pct:.1f}%")
        if drawdown >= self.max_drawdown_pct:
            return BuyHalt("max_drawdown", f"просадка {drawdown:.1f}% при пределе {self.max_drawdown_pct:.1f}%")
        if drawdown >= self.soft_halt_drawdown_pct:
            return BuyHalt("soft_halt", f"просадка {drawdown:.1f}% при пороге {self.soft_halt_drawdown_pct:.1f}%")
        return None

    def get_state(self) -> RiskState:
        """Snapshot of current risk state (for /status, daily briefing, logs)."""
        self._maybe_roll_day()
        total = self._total_wins + self._total_losses
        wr = (self._total_wins / total) if total > 0 else 0.55
        wlr = (self._avg_win_usd / self._avg_loss_usd) if self._avg_loss_usd > 0 else 1.5
        return RiskState(
            daily_loss_usd=min(0.0, self._daily_realized_pnl),  # backward compat
            daily_realized_pnl=self._daily_realized_pnl,
            daily_loss_limit_usd=self.daily_loss_limit_usd,
            daily_trade_count=self._daily_trade_count,
            daily_trade_limit=self.daily_trade_limit,
            max_drawdown_pct=self._max_drawdown_seen * 100.0,
            current_drawdown_pct=self._current_drawdown_pct,
            soft_halt_active=self._soft_halt_active,
            daily_halt_active=self._daily_realized_pnl <= -self.daily_loss_limit_usd,
            peak_equity_usd=self._peak_equity,
            current_equity_usd=self._current_equity,
            last_reset_date=self._today,
            blocked_count_today=self._daily_blocked,
            passed_count_today=self._daily_passed,
            win_rate=round(wr, 3),
            win_loss_ratio=round(wlr, 3),
            total_wins=self._total_wins,
            total_losses=self._total_losses,
            drawdown_freeze_active=self._drawdown_freeze_active,
            consecutive_losses=self._consecutive_losses,
        )

    def get_daily_briefing_lines(self) -> list[str]:
        """Human-readable lines for the daily Telegram briefing."""
        state = self.get_state()
        lines = [
            f"📅 <b>Daily Risk Report</b> ({state.last_reset_date})",
            f"  Realized PnL today: <b>${state.daily_realized_pnl:+.2f}</b> "
            f"(limit -${state.daily_loss_limit_usd:.2f})",
            f"  Trades: {state.daily_trade_count}/{state.daily_trade_limit} "
            f"(blocked: {state.blocked_count_today})",
            f"  Max drawdown: {state.max_drawdown_pct:.1f}% "
            f"(current: {state.current_drawdown_pct:.1f}%)",
        ]
        if state.soft_halt_active:
            lines.append("  ⚠️ Soft-halt active: treated as hard block")
        if state.daily_halt_active:
            lines.append("  🔴 Daily loss limit hit — trading halted until midnight")
        # v12.6: Pump detector summary
        if self.pump_detector is not None:
            pd_stats = self.pump_detector.stats()
            active = pd_stats.get("active_blacklist_size", 0)
            if active > 0:
                lines.append(
                    f"  🚨 Pump-blacklist: {active} active item(s) "
                    f"(total detections: {pd_stats.get('total_detections', 0)})"
                )
        return lines

    # ----------------------------------------------------------------
    # Internals
    # ----------------------------------------------------------------
    def _current_date(self) -> str:
        return clock.now_utc().strftime("%Y-%m-%d")

    def _maybe_roll_day(self) -> None:
        """If we've crossed into a new UTC day, reset the daily counters."""
        today = self._current_date()
        if today != self._today:
            logger.info(
                f"[RiskManager] New day detected ({self._today} → {today}); "
                f"resetting daily stats. Yesterday: PnL ${self._daily_realized_pnl:+.2f}, "
                f"{self._daily_trade_count} trades."
            )
            last_halt = self._current_halt()
            if last_halt is not None:
                self.note_halt(last_halt)
            self.previous_day = DaySummary(
                date=self._today,
                realized_pnl=self._daily_realized_pnl,
                trade_count=self._daily_trade_count,
                blocked_count=self._daily_blocked,
                halts=tuple(self._halts_today.values()),
            )
            self._halts_today = {}
            self._today = today
            self._daily_realized_pnl = 0.0
            self._daily_trade_count = 0
            self._daily_blocked = 0
            self._daily_passed = 0
            self._trades_today = []
            # Reset consecutive-loss tracking on new day to allow recovery
            self._consecutive_losses = 0
            self._drawdown_freeze_active = False

    def _update_equity(self, current_equity_usd: float) -> None:
        """Update the current equity and recompute drawdown.

        In DRY_RUN the cash and the rows change together, so every reading may be the peak. With real
        money only the first one is: the others wait for settle_equity.
        """
        self._current_equity = current_equity_usd
        if Config.DRY_RUN or self._peak_equity <= 0:
            self._set_equity_peaks([*self._equity_peaks.items(), (self._open_buys, current_equity_usd)])
        self._recompute_drawdown()
        # Not in track_open_buys: there the cash may be older than the refund
        self._max_drawdown_seen = max(self._max_drawdown_seen, self._current_drawdown_pct / 100.0)

    def settle_equity(self, external: float | None = None) -> None:
        """The current equity was read after the sales were checked: let it raise the peak.

        DMarket moves the money, the bot closes the rows, and in between an item is counted twice:
        as money and as a row. So the peak takes only what two such readings in a row agree on.
        `external` = cash + all buys of the bot - its net sales: trades do not change it, a refund does.
        """
        if Config.DRY_RUN:
            return
        reading = (self._open_buys, self._current_equity)
        if self._last_reading is not None:
            lower = min(reading, self._last_reading, key=lambda r: r[1])
            self._set_equity_peaks([*self._equity_peaks.items(), lower])
            self._recompute_drawdown()
        self._last_reading = reading
        if external is None:
            return
        # Buys open before the first reading (a state of an older version): their refund may already be
        # in it, so all of their price may have come back, until the inventory confirms them
        first_rise = math.inf if self._external is None else 0.0
        settled = external if self._external is None else min(external, self._external)
        self._external = external
        for row_id in self._open_buys:
            low, rise = self._rises.get(row_id, (settled, first_rise))
            low = min(low, settled)
            self._rises[row_id] = (low, max(rise, settled - low))

    def _take_refunds(self, lost: dict[int, float]) -> dict[int, float]:
        """How much of the price of each lost buy came back. One refund is not counted twice.

        A refund takes the lower part of the growth of its buy (from low to low + rise). The other buys
        lose only what they share with it: a buy made after the refund keeps all of its own growth.
        """
        refunds: dict[int, float] = {}
        for lost_id, price in sorted(lost.items(), key=lambda x: x[1]):
            start, grown = self._rises.pop(lost_id, (0.0, 0.0))
            refund = refunds[lost_id] = min(price, grown)
            for row_id, (low, rise) in self._rises.items():
                used = max(0.0, min(start + refund, low + rise) - max(start, low))
                self._rises[row_id] = (low + used, rise - used)
        return refunds

    @property
    def _peak_equity(self) -> float:
        return max(self._equity_peaks.values())

    @_peak_equity.setter
    def _peak_equity(self, value: float) -> None:
        self._equity_peaks = {frozenset(): value}

    def _set_equity_peaks(self, peaks: Iterable[tuple[frozenset[int], float]]) -> None:
        """Keep only the peaks that can still become the highest one."""
        best: dict[frozenset[int], float] = {}
        for buys, value in peaks:
            best[buys] = max(value, best.get(buys, value))
        # Writing buys off lowers a peak by their refunds, so a peak that is not higher than one
        # counted with fewer of the same buys will never be above it
        self._equity_peaks = {
            buys: value for buys, value in best.items()
            if not any(fewer < buys and other >= value for fewer, other in best.items())
        }

    def known_buys(self) -> set[int]:
        return set(self._open_buys).union(*self._equity_peaks)

    def confirm_buys(self, seen: set[int]) -> None:
        """These items are in the real inventory: the equity they were counted in so far was true."""
        self._set_equity_peaks((buys - seen, value) for buys, value in self._equity_peaks.items())
        if self._last_reading is not None:
            self._last_reading = (self._last_reading[0] - seen, self._last_reading[1])
        if self._external is not None:
            self._rises.update({row_id: (self._external, 0.0) for row_id in seen & self._open_buys})

    def track_open_buys(self, open_buys: set[int], lost: dict[int, float]) -> None:
        """Take the written-off buys (row id -> price) out of the equity they were counted in.

        A cancelled buy is refunded while its row is still open, and the equity holds its price twice.
        Left in the peak, that sum is a false drawdown when the row is written off. So the peaks lose
        what came back, and the equity loses the whole price: money that did not come back is a loss.
        """
        refunds = self._take_refunds(lost)

        def sum_of(amounts: dict[int, float], buys: frozenset[int]) -> float:
            return sum(amounts.get(row_id, 0.0) for row_id in buys)

        old_peak = self._peak_equity
        self._current_equity -= sum_of(lost, self._open_buys)
        self._set_equity_peaks(
            (buys & open_buys, value - sum_of(refunds, buys)) for buys, value in self._equity_peaks.items()
        )
        if self._last_reading is not None:
            buys, value = self._last_reading
            self._last_reading = (buys & open_buys, value - sum_of(refunds, buys))
        self._open_buys = frozenset(open_buys)
        self._rises = {row_id: rise for row_id, rise in self._rises.items() if row_id in open_buys}
        if self._external is not None:
            for row_id in open_buys - self._rises.keys():
                self._rises[row_id] = (self._external, 0.0)
        if lost:
            logger.info(f"[RiskManager] buys written off: peak ${old_peak:.2f} -> ${self._peak_equity:.2f}")
            self._recompute_drawdown()

    def _recompute_drawdown(self) -> None:
        if self._peak_equity > 0:
            dd = (self._peak_equity - self._current_equity) / self._peak_equity
            self._current_drawdown_pct = max(0.0, dd) * 100.0  # above a peak that is not settled yet
