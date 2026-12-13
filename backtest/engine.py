"""Backtest v2 execution engine (tick loop, O1 exit-before-buy, O3, equity tracking)."""

from __future__ import annotations

import asyncio
import inspect
import logging
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from backtest.fake_client import FakeDMarketClient, TickQuote
from backtest.history_index import HistoryIndex
from backtest.snapshots import is_valid_quote
import src.config as cfg_mod
from src.core.event_shield import event_shield
from src.core.sandbox_scenarios import scenario_engine
from src.core.target_sniping import cycle_orchestrator as orch_mod
from src.core.target_sniping import execution as execution_mod
from src.core.target_sniping import filter as filter_mod
from src.core.target_sniping import inventory as inventory_mod
from src.core.target_sniping import ranking as ranking_mod
from src.core.target_sniping import sandbox as sandbox_mod
from src.core.target_sniping import scanner as scanner_mod
from src.core.target_sniping import validations as validations_mod
from src.core.target_sniping.core import SnipingLoop
from src.db.price_history import price_db
from src.utils import clock
from src.utils.fee_utils import get_sell_fee_rate

logger = logging.getLogger("BacktestEngine")


class StubNotifier:
    """In-memory Telegram notifier stub that counts calls without network."""

    def __init__(self) -> None:
        self.calls: int = 0
        self.events: list[str] = []

    async def _hit(self, name: str) -> bool:
        self.calls += 1
        self.events.append(name)
        return False

    async def buy(self, *args: Any, **kwargs: Any) -> bool:
        return await self._hit("buy")

    async def sell(self, *args: Any, **kwargs: Any) -> bool:
        return await self._hit("sell")

    async def equity_milestone(self, *args: Any, **kwargs: Any) -> bool:
        return await self._hit("equity_milestone")

    async def error(self, *args: Any, **kwargs: Any) -> bool:
        return await self._hit("error")

    async def crash(self, *args: Any, **kwargs: Any) -> bool:
        return await self._hit("crash")

    async def circuit_open(self, *args: Any, **kwargs: Any) -> bool:
        return await self._hit("circuit_open")

    async def daily_briefing(self, *args: Any, **kwargs: Any) -> bool:
        return await self._hit("daily_briefing")

    async def custom(self, *args: Any, **kwargs: Any) -> bool:
        return await self._hit("custom")


@dataclass
class BacktestConfig:
    """Parameters for a single backtest run."""

    start_balance_usd: float = 100.0
    warmup_end_ts: int = 1792673400
    game_id: str = "a8db"
    trade_lock_hours: int = 168
    price_history_recording_enabled: bool = False
    seasonal_timing_enabled: bool = True
    tracked_titles: list[str] = field(default_factory=list)
    mode: str = "M0"
    capital_velocity_enabled: bool | None = None
    max_same_item_holdings: int | None = None
    config_overrides: dict[str, Any] = field(default_factory=dict)
    history_index: bool = False  # O6: in-memory price_history index (result-preserving)
    buy_inverted: bool = True  # O3; False = O3b, no offer on inverted ticks


# O5 (2026-12-06): допустимые переопределения Config и их типы; проверяются до любых изменений.
ALLOWED_CONFIG_OVERRIDES: dict[str, type | tuple[type, ...]] = {
    "MIN_SPREAD_PCT": (int, float),
    "MAX_SAME_ITEM_HOLDINGS": int,
    "PRICE_RANGE_SCAN_ENABLED": bool,
}

# O5 v2 (подтверждена владельцем 2026-12-06): профиль «как на Deck» — поля .env Deck,
# влияющие на путь покупки. Значения зафиксированы здесь; .env при прогоне не читается.
DECK_PROFILE_NAME = "DECK_2026_12_06"
DECK_PROFILE_2026_12_06: dict[str, Any] = {
    "MIN_SPREAD_PCT": 1.5,
    "MAX_SAME_ITEM_HOLDINGS": 2,
    "PRICE_RANGE_SCAN_ENABLED": False,
}

# Модули, читающие поля профиля через `from src.config import Config`, которых нет среди
# прямых импортов engine; берутся из sys.modules (без импорта с побочными эффектами).
_EXTRA_CONFIG_MODULES: tuple[str, ...] = (
    "src.core.target_sniping.core",
    "src.core.target_sniping.demand_strategy",
    "src.core.target_sniping.resale_pricing",
    "src.strategies.base",
)


def load_titles_v1(path: Path | None = None) -> list[str]:
    """Load the 300 tracked titles from src/collector/titles_v1.txt."""
    target = path or (Path(__file__).resolve().parent.parent / "src" / "collector" / "titles_v1.txt")
    return [line.strip() for line in target.read_text(encoding="utf-8").splitlines() if line.strip()]


def _config_targets() -> list[Any]:
    seen: set[int] = set()
    targets: list[Any] = []
    for mod in (
        cfg_mod,
        orch_mod,
        execution_mod,
        filter_mod,
        inventory_mod,
        ranking_mod,
        sandbox_mod,
        scanner_mod,
        validations_mod,
    ):
        cfg_obj = getattr(mod, "Config", None)
        if cfg_obj is not None and id(cfg_obj) not in seen:
            seen.add(id(cfg_obj))
            targets.append(cfg_obj)
    for name in _EXTRA_CONFIG_MODULES:
        extra_mod = sys.modules.get(name)
        cfg_obj = getattr(extra_mod, "Config", None) if extra_mod is not None else None
        if cfg_obj is not None and id(cfg_obj) not in seen:
            seen.add(id(cfg_obj))
            targets.append(cfg_obj)
    return targets


def _snapshot_config_attrs() -> list[tuple[Any, dict[str, Any]]]:
    keys = (
        "DRY_RUN",
        "TRADE_LOCK_HOURS",
        "PRICE_HISTORY_RECORDING_ENABLED",
        "SEASONAL_TIMING_ENABLED",
        "TRACKED_TITLES",
        "LOW_FEE_ITEMS_SCAN_ENABLED",
        "CVD_ENABLED",
        "VWAP_FILTER_ENABLED",
        "VPIN_ENABLED",
        "MAX_PRICE_USD",
        "MIN_PRICE_USD",
        "MAX_SNIPING_PRICE_FLOOR",
        "MAX_SNIPING_PRICE_BALANCE_FRACTION",
        "BALANCE_RESERVE_USD",
        "MAX_DAILY_TRADES",
        "CAPITAL_VELOCITY_ENABLED",
        "MAX_SAME_ITEM_HOLDINGS",
        "MIN_SPREAD_PCT",
        "PRICE_RANGE_SCAN_ENABLED",
    )
    snaps: list[tuple[Any, dict[str, Any]]] = []
    for cfg_obj in _config_targets():
        snap = {
            k: (list(getattr(cfg_obj, k)) if k == "TRACKED_TITLES" else getattr(cfg_obj, k))
            for k in keys
        }
        snaps.append((cfg_obj, snap))
    return snaps


def _restore_config_attrs(snaps: list[tuple[Any, dict[str, Any]]]) -> None:
    for cfg_obj, snap in snaps:
        for key, val in snap.items():
            setattr(cfg_obj, key, val)


def apply_backtest_config(bt_cfg: BacktestConfig) -> None:
    """Apply backtest settings onto all Config references used by target_sniping."""
    for key, val in bt_cfg.config_overrides.items():
        expected = ALLOWED_CONFIG_OVERRIDES.get(key)
        if expected is None:
            raise ValueError(f"Unsupported config_overrides key: {repr(key)}")
        if isinstance(val, bool) and expected is not bool:
            raise ValueError(f"Bad type for config_overrides[{repr(key)}]: bool")
        if not isinstance(val, expected):
            raise ValueError(f"Bad type for config_overrides[{repr(key)}]: {type(val).__name__}")
    titles = list(bt_cfg.tracked_titles) if bt_cfg.tracked_titles else load_titles_v1()
    for cfg_obj in _config_targets():
        cfg_obj.DRY_RUN = True
        cfg_obj.TRADE_LOCK_HOURS = bt_cfg.trade_lock_hours
        cfg_obj.PRICE_HISTORY_RECORDING_ENABLED = bt_cfg.price_history_recording_enabled
        cfg_obj.SEASONAL_TIMING_ENABLED = bt_cfg.seasonal_timing_enabled
        cfg_obj.TRACKED_TITLES = list(titles)
        if bt_cfg.capital_velocity_enabled is not None:
            cfg_obj.CAPITAL_VELOCITY_ENABLED = bt_cfg.capital_velocity_enabled
        if bt_cfg.max_same_item_holdings is not None:
            cfg_obj.MAX_SAME_ITEM_HOLDINGS = bt_cfg.max_same_item_holdings
        for key, val in bt_cfg.config_overrides.items():
            setattr(cfg_obj, key, val)


def _install_loop_overrides(loop: SnipingLoop, stub_notifier: StubNotifier) -> None:
    """Disable sandbox randomness, postprocess, and Telegram notifications on loop."""
    async def _noop_latency(client_type: str = "dmarket") -> None:
        return None

    async def _noop_postprocess(ctx: Any) -> None:
        return None

    loop._simulate_competition = lambda margin: True  # type: ignore[method-assign]
    loop._maybe_inject_error = lambda method_name: None  # type: ignore[method-assign]
    loop._simulate_network_latency = _noop_latency  # type: ignore[method-assign]
    loop._stage_postprocess = _noop_postprocess  # type: ignore[method-assign]
    execution_mod._get_notifier = lambda: stub_notifier
    if hasattr(loop, "pump_detector") and loop.pump_detector is not None:
        loop.pump_detector.notifier = stub_notifier


def _compute_cash_balance(start_balance: float) -> float:
    """D8: cash = start - sum(buy_price of every bought row) + sum(sold (sell_price - fee_paid)).

    Every row except 'failed' was paid for, whatever its status now (idle, listed,
    selling, sold, phantom). Until 2026-12-10 only 'idle' rows were charged: a sold or
    listed item's purchase price vanished from cash, so realised losses raised equity and
    the soft halt never saw them. 'failed' is never set by the bot (schema comment
    only); a rollback refund (resale_prod only) does not occur in DRY_RUN backtests.
    'phantom' (bought, then missing from the real inventory) is set only by the PROD
    reconciliation (src/core/target_sniping/inventory.py, returns early under DRY_RUN),
    so it does not occur in backtests either; if it did, the row stays charged.
    """
    rows = price_db.state_conn.execute(
        "SELECT buy_price, sell_price, fee_paid, status FROM virtual_inventory WHERE status != 'failed'"
    ).fetchall()
    paid = sum(float(r["buy_price"] or 0.0) for r in rows)
    closed_net = sum(
        float(r["sell_price"] or 0.0) - float(r["fee_paid"] or 0.0) for r in rows if r["status"] == "sold"
    )
    return start_balance - paid + closed_net


def _held_positions() -> list[dict[str, Any]]:
    """Rows still held: the same rows _compute_cash_balance charged and has not yet
    credited (everything except 'sold' and 'failed'), so the equity mark covers
    listed/selling items too and does not show their price as a drawdown."""
    rows = price_db.state_conn.execute(
        "SELECT hash_name, buy_price FROM virtual_inventory WHERE status NOT IN ('sold', 'failed')"
    ).fetchall()
    return [dict(r) for r in rows]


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


class SleepLoopGuardError(RuntimeError):
    """Raised when asyncio.sleep is called excessively within a single tick."""


class SleepTracker:
    """Count asyncio.sleep calls/sites and optionally fast-forward sleep(x) -> sleep(0)."""

    def __init__(
        self,
        *,
        fast_sleep: bool = True,
        max_calls_per_tick: int = 20_000,
        repo_root: Path | None = None,
    ) -> None:
        self.fast_sleep = fast_sleep
        self.max_calls_per_tick = max_calls_per_tick
        self.repo_root = (repo_root or Path(__file__).resolve().parent.parent).resolve()
        self.calls_total: int = 0
        self.requested_sec_total: float = 0.0
        self.per_tick_calls: int = 0
        self.sites: dict[str, dict[str, Any]] = {}
        self._orig_sleep: Any = None
        self._installed: bool = False

    def _caller_loc(self) -> str:
        frame = inspect.currentframe()
        caller = frame.f_back.f_back if frame is not None and frame.f_back is not None else None
        if caller is None:
            return "<unknown>:0"
        filename = caller.f_code.co_filename
        lineno = caller.f_lineno
        try:
            rel = Path(filename).resolve().relative_to(self.repo_root)
            return f"{rel}:{lineno}"
        except (ValueError, OSError):
            return f"{filename}:{lineno}"

    def begin_tick(self) -> None:
        self.per_tick_calls = 0

    def install(self) -> None:
        if self._installed:
            return
        orig_sleep = asyncio.sleep
        self._orig_sleep = orig_sleep
        tracker = self

        async def _patched_sleep(delay: float, result: Any = None) -> Any:
            loc = tracker._caller_loc()
            req = float(delay)
            tracker.calls_total += 1
            tracker.requested_sec_total += req
            tracker.per_tick_calls += 1
            site = tracker.sites.get(loc)
            if site is None:
                tracker.sites[loc] = {"calls": 1, "requested_sec": req}
            else:
                site["calls"] += 1
                site["requested_sec"] += req
            if tracker.per_tick_calls > tracker.max_calls_per_tick:
                top_sites = sorted(
                    tracker.sites.items(),
                    key=lambda kv: (-int(kv[1]["calls"]), kv[0]),
                )[:10]
                sites_desc = ", ".join(f"{k} ({v['calls']})" for k, v in top_sites)
                raise SleepLoopGuardError(
                    f"Sleep loop guard triggered: {tracker.per_tick_calls} > "
                    f"{tracker.max_calls_per_tick} calls in a single tick; sites: {sites_desc}"
                )
            actual_delay = 0.0 if tracker.fast_sleep else delay
            return await orig_sleep(actual_delay, result=result)

        asyncio.sleep = _patched_sleep  # type: ignore[assignment]
        self._installed = True

    def uninstall(self) -> None:
        if self._installed and self._orig_sleep is not None:
            asyncio.sleep = self._orig_sleep  # type: ignore[assignment]
            self._installed = False

    def summary(self) -> dict[str, Any]:
        return {
            "fast_sleep": self.fast_sleep,
            "sleep_calls_total": self.calls_total,
            "sleep_requested_sec_total": round(self.requested_sec_total, 6),
            "sleep_sites": {
                loc: {
                    "calls": int(data["calls"]),
                    "requested_sec": round(float(data["requested_sec"]), 6),
                }
                for loc, data in sorted(self.sites.items())
            },
        }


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


_BLOCK_PREFIX_RE = re.compile(r" @ \$-?\d+(?:\.\d+)?: ")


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


async def run_backtest(
    timeline: list[tuple[int, dict[str, TickQuote]]],
    bt_cfg: BacktestConfig,
    sleep_tracker: SleepTracker | None = None,
) -> dict[str, Any]:
    """Run deterministic offline backtest over chronological (tick_ts, quotes) timeline."""
    orig_cfg = _snapshot_config_attrs()
    orig_get_notifier = execution_mod._get_notifier
    apply_backtest_config(bt_cfg)
    active_cfg = cfg_mod.Config
    applied_config = {
        "DRY_RUN": bool(active_cfg.DRY_RUN),
        "TRADE_LOCK_HOURS": int(active_cfg.TRADE_LOCK_HOURS),
        "PRICE_HISTORY_RECORDING_ENABLED": bool(active_cfg.PRICE_HISTORY_RECORDING_ENABLED),
        "SEASONAL_TIMING_ENABLED": bool(active_cfg.SEASONAL_TIMING_ENABLED),
        "CAPITAL_VELOCITY_ENABLED": bool(active_cfg.CAPITAL_VELOCITY_ENABLED),
        "CAPITAL_VELOCITY_MIN": float(active_cfg.CAPITAL_VELOCITY_MIN),
        "MAX_SAME_ITEM_HOLDINGS": int(active_cfg.MAX_SAME_ITEM_HOLDINGS),
        "STRICT_MICROSTRUCTURE_FILTERS": bool(active_cfg.STRICT_MICROSTRUCTURE_FILTERS),
        "COMPOSITE_SCORE_ENABLED": bool(active_cfg.COMPOSITE_SCORE_ENABLED),
        "AGE_FILTER_ENABLED": bool(active_cfg.AGE_FILTER_ENABLED),
        "MIN_SPREAD_PCT": float(active_cfg.MIN_SPREAD_PCT),
        "PRICE_RANGE_SCAN_ENABLED": bool(active_cfg.PRICE_RANGE_SCAN_ENABLED),
    }
    # Algorithm flags as seen by the bot (set via env in run_one.py exploratory modes M1-ALL/M1-ALLC).
    for flag in (
        "OFI_ENABLED", "MICRO_PRICE_ENABLED", "DOM_GAP_ENABLED", "STOIKOV_MICRO_PRICE_ENABLED",
        "MULTI_LEVEL_OBI_ENABLED", "QUEUE_IMBALANCE_ENABLED", "AS_ENABLED", "VWAP_BANDS_ENABLED",
        "SLIPPAGE_GATE_ENABLED", "CVD_ENABLED", "VPIN_ENABLED", "ADVERSER_SELECTION_ENABLED",
        "VOL_REGIME_ENABLED", "ROLL_MODEL_ENABLED", "VOLUME_PROFILE_ENABLED", "SMART_REPRICE_ENABLED",
    ):
        applied_config[flag] = bool(getattr(active_cfg, flag))
    applied_titles = list(active_cfg.TRACKED_TITLES)

    stub_notifier = StubNotifier()
    client = FakeDMarketClient(
        balance_provider=lambda: _compute_cash_balance(bt_cfg.start_balance_usd),
        warmup_end_ts=bt_cfg.warmup_end_ts,
        buy_inverted=bt_cfg.buy_inverted,
    )
    loop = SnipingLoop(client=client)
    _install_loop_overrides(loop, stub_notifier)

    sniping_logger = logging.getLogger("SnipingBot")
    vel_handler = _VelocityLogCounter()
    sniping_logger.addHandler(vel_handler)

    dyn_risk_logger = logging.getLogger("DynamicRiskManager")
    soft_halt_handler = _SoftHaltLogCounter()
    dyn_risk_logger.addHandler(soft_halt_handler)

    last_valid_quote: dict[str, tuple[float, float, int]] = {}
    buy_trades: list[dict[str, Any]] = []
    closed_trades: list[dict[str, Any]] = []
    exit_shift_count = 0
    cycles_total = 0
    drawdown_freeze_skips = 0
    peak_equity = bt_cfg.start_balance_usd
    max_drawdown = 0.0
    final_equity = bt_cfg.start_balance_usd

    history_index = HistoryIndex(price_db) if bt_cfg.history_index else None
    if history_index is not None:
        history_index.install()

    try:
        for tick_ts, quotes in timeline:
            if sleep_tracker is not None:
                sleep_tracker.begin_tick()
            clock.set_now(float(tick_ts))
            client.set_tick(tick_ts, quotes)

            for title, q in quotes.items():
                if is_valid_quote(q.best_ask, q.best_bid):
                    last_valid_quote[title] = (q.best_bid, q.best_ask, tick_ts)

            # O1: Close positions with unlock_at <= tick_ts BEFORE run_cycle
            unlocked = price_db.get_virtual_inventory(status="idle", only_unlocked=True)
            for item in unlocked:
                title = str(item["hash_name"])
                row_id = int(item["id"])  # type: ignore[arg-type]
                buy_price = float(item["buy_price"])  # type: ignore[arg-type]
                q = quotes.get(title)
                if q is None or not is_valid_quote(q.best_ask, q.best_bid):
                    exit_shift_count += 1
                    continue

                sell_price = q.best_bid
                ask_at_exit = q.best_ask
                fee = sell_price * get_sell_fee_rate()
                pnl = sell_price - buy_price - fee
                acquired_at = float(item["acquired_at"])  # type: ignore[arg-type]
                price_db.record_virtual_sale(row_id, sell_price=sell_price, fee_paid=fee)
                loop.risk.record_trade_outcome(pnl_usd=pnl, trade_type="sell", item_title=title)
                closed_trades.append({
                    "row_id": row_id,
                    "title": title,
                    "buy_price": round(buy_price, 6),
                    "sell_price": round(sell_price, 6),
                    "ask_at_exit": round(ask_at_exit, 6),
                    "fee": round(fee, 6),
                    "pnl": round(pnl, 6),
                    "acquired_at": acquired_at,
                    "unlock_at": float(item["unlock_at"]),  # type: ignore[arg-type]
                    "exit_ts": tick_ts,
                    "hold_seconds": int(tick_ts - acquired_at),
                })

            ids_before = {
                int(it["id"])  # type: ignore[arg-type]
                for it in price_db.get_virtual_inventory(status="idle", only_unlocked=False)
            }
            cycles_total += 1
            await loop.run_cycle(bt_cfg.game_id)

            if loop.risk.get_state().drawdown_freeze_active:
                drawdown_freeze_skips += 1

            if loop._background_tasks:
                await asyncio.gather(*list(loop._background_tasks), return_exceptions=True)

            for it in price_db.get_virtual_inventory(status="idle", only_unlocked=False):
                rid = int(it["id"])  # type: ignore[arg-type]
                if rid not in ids_before:
                    t_name = str(it["hash_name"])
                    q_buy = quotes.get(t_name)
                    if q_buy is not None:
                        buy_trades.append({
                            "row_id": rid,
                            "title": t_name,
                            "tick_ts": tick_ts,
                            "buy_price": round(float(it["buy_price"]), 6),  # type: ignore[arg-type]
                            "bid": round(q_buy.best_bid, 6),
                            "ask": round(q_buy.best_ask, 6),
                            "ask_count": q_buy.ask_count,
                            "bid_count": q_buy.bid_count,
                            "inverted": q_buy.best_ask < q_buy.best_bid,
                        })

            # Mark equity at end of tick
            open_items = _held_positions()
            open_val = sum(
                (
                    last_valid_quote[str(it["hash_name"])][0]
                    if str(it["hash_name"]) in last_valid_quote
                    else float(it["buy_price"])  # type: ignore[arg-type]
                )
                * 0.95
                for it in open_items
            )
            cash = _compute_cash_balance(bt_cfg.start_balance_usd)
            equity = cash + open_val
            if equity > peak_equity:
                peak_equity = equity
            dd = (peak_equity - equity) / peak_equity if peak_equity > 0 else 0.0
            if dd > max_drawdown:
                max_drawdown = dd
            final_equity = equity
        risk_state = loop.risk.get_state()
        decision_skip_reasons, missed_opportunity_reasons, risk_event_types = _collect_reason_summaries()
        risk_block_reasons = _collect_risk_block_reasons()
        open_end = price_db.get_virtual_inventory(status="idle", only_unlocked=False)
        open_positions: list[dict[str, Any]] = []
        for it in open_end:
            t_name = str(it["hash_name"])
            b_price = float(it["buy_price"])  # type: ignore[arg-type]
            lv = last_valid_quote.get(t_name)
            if lv is not None:
                open_positions.append({
                    "row_id": int(it["id"]),  # type: ignore[arg-type]
                    "title": t_name,
                    "buy_price": round(b_price, 6),
                    "bid": round(lv[0], 6),
                    "ask": round(lv[1], 6),
                    "tick_ts": lv[2],
                    "no_valid_tick": False,
                })
            else:
                open_positions.append({
                    "row_id": int(it["id"]),  # type: ignore[arg-type]
                    "title": t_name,
                    "buy_price": round(b_price, 6),
                    "bid": None,
                    "ask": None,
                    "tick_ts": None,
                    "no_valid_tick": True,
                })
    finally:
        if history_index is not None:
            history_index.uninstall()
        sniping_logger.removeHandler(vel_handler)
        dyn_risk_logger.removeHandler(soft_halt_handler)
        clock.clear()
        execution_mod._get_notifier = orig_get_notifier
        _restore_config_attrs(orig_cfg)

    buy_turnover = sum(b["buy_price"] for b in buy_trades)
    sell_turnover = sum(t["sell_price"] for t in closed_trades)
    totals_by_title: dict[str, int] = {}
    inverted_by_title: dict[str, int] = {}
    for _, quotes in timeline:
        for t_name, q in quotes.items():
            totals_by_title[t_name] = totals_by_title.get(t_name, 0) + 1
            if q.best_ask < q.best_bid:
                inverted_by_title[t_name] = inverted_by_title.get(t_name, 0) + 1
    title_inversion_share = {
        t_name: round(inverted_by_title.get(t_name, 0) / totals_by_title[t_name], 6)
        for t_name in sorted(totals_by_title.keys())
    }
    title_tick_count = {t_name: totals_by_title[t_name] for t_name in sorted(totals_by_title.keys())}

    return {
        "mode": bt_cfg.mode,
        "buy_inverted": bt_cfg.buy_inverted,
        "ticks_total": len(timeline),
        "cycles_total": cycles_total,
        "velocity_skips": vel_handler.count,
        "soft_halt_rejections": soft_halt_handler.count,
        "drawdown_freeze_skips": drawdown_freeze_skips,
        "start_balance_usd": round(bt_cfg.start_balance_usd, 6),
        "final_cash_usd": round(_compute_cash_balance(bt_cfg.start_balance_usd), 6),
        "final_equity_usd": round(final_equity, 6),
        "peak_equity_usd": round(peak_equity, 6),
        "max_drawdown": round(max_drawdown, 6),
        "closed_trades_count": len(closed_trades),
        "open_positions_count": len(open_positions),
        "exit_shift_count": exit_shift_count,
        "daily_realized_pnl": round(risk_state.daily_realized_pnl, 6),
        "unique_titles_bought": len({b["title"] for b in buy_trades}),
        "buy_turnover_usd": round(buy_turnover, 6),
        "sell_turnover_usd": round(sell_turnover, 6),
        "turnover_usd": round(buy_turnover + sell_turnover, 6),
        "decision_skip_reasons": decision_skip_reasons,
        "missed_opportunity_reasons": missed_opportunity_reasons,
        "risk_event_types": risk_event_types,
        "risk_block_reasons": risk_block_reasons,
        "notifier_calls": stub_notifier.calls,
        "unknown_calls": list(client.unknown_calls),
        "network_attempts": len(client.network_attempts),
        "call_counts": dict(sorted(client.call_counts.items())),
        "buy_trades": buy_trades,
        "closed_trades": closed_trades,
        "open_positions": open_positions,
        "events_loaded": len(event_shield.events),
        "scenario_event": scenario_engine.current_event,
        "scenario_modifier": scenario_engine.get_price_modifier(),
        "applied_config": applied_config,
        "config_overrides": dict(sorted(bt_cfg.config_overrides.items())),
        "history_index": bool(bt_cfg.history_index),
        "history_index_ties": history_index.ties if history_index is not None else 0,
        "applied_titles": applied_titles,
        "title_inversion_share": title_inversion_share,
        "title_tick_count": title_tick_count,
    }
