"""Isolated process entry point for running a single backtest (python -I -B)."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import platform
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

import dotenv

_DOTENV_CALLS = 0


def _noop_load_dotenv(*args: object, **kwargs: object) -> bool:
    """Disable .env loading in isolated backtest process and count invocations."""
    global _DOTENV_CALLS
    _DOTENV_CALLS += 1
    return False


def _noop_dotenv_values(*args: object, **kwargs: object) -> dict[str, str]:
    """Disable dotenv_values in isolated backtest process."""
    return {}


def _install_dotenv_guards() -> None:
    """Patch dotenv loaders in the isolated subprocess before any src.* import."""
    dotenv.load_dotenv = _noop_load_dotenv  # type: ignore[assignment]
    dotenv.dotenv_values = _noop_dotenv_values  # type: ignore[assignment]

SECRET_ENV_NAMES = (
    "DMARKET_PUBLIC_KEY",
    "DMARKET_SECRET_KEY",
    "TELEGRAM_BOT_TOKEN",
    "TELEGRAM_CHAT_ID",
    "ENCRYPTION_KEY",
    "VAULT_ADDR",
    "VAULT_TOKEN",
)


# Exploratory modes (2026-12-13, owner request «прогон … с включенными алгоритмическими файлами»):
# M1 plus every microstructure algorithm flag that defaults to False in src/config.py, set via env
# (src/config.py itself is not changed). M1-ALL leaves COMPOSITE_SCORE_ENABLED off: with no trade
# history in the backtest (FakeDMarketClient.get_last_sales returns []) the composite score is 0.0 and
# filter.py rejects every candidate (composite < 0.2). M1-ALLC turns it on as well.
ALGO_FLAGS_ALL: tuple[str, ...] = (
    "STRICT_MICROSTRUCTURE_FILTERS",
    "MICRO_PRICE_ENABLED",
    "DOM_GAP_ENABLED",
    "STOIKOV_MICRO_PRICE_ENABLED",
    "QUEUE_IMBALANCE_ENABLED",
    "AS_ENABLED",
    "VWAP_BANDS_ENABLED",
    "CVD_ENABLED",
    "VPIN_ENABLED",
    "ADVERSER_SELECTION_ENABLED",
    "VOL_REGIME_ENABLED",
    "ROLL_MODEL_ENABLED",
    "VOLUME_PROFILE_ENABLED",
)
# 2026-12-14: OFI_ENABLED, MULTI_LEVEL_OBI_ENABLED, SLIPPAGE_GATE_ENABLED, SMART_REPRICE_ENABLED dropped —
# the code paths they gated were removed (research/dmarket-backtest-plan-2026-12-14.md, Q1-Q2);
# the flags themselves remain in src/config.py until the owner removes them.
ALGO_MODES: dict[str, tuple[str, ...]] = {
    "M1-ALL": ALGO_FLAGS_ALL,
    "M1-ALLC": (*ALGO_FLAGS_ALL, "COMPOSITE_SCORE_ENABLED"),
}
M1_FAMILY: frozenset[str] = frozenset({"M1", "M1-E3", "M1-S0", *ALGO_MODES})


def build_isolated_env(
    work_dir: Path,
    data_dir: Path,
    mode: str = "M0",
    base_env: dict[str, str] | None = None,
) -> dict[str, str]:
    """Build an explicit minimal environment dict without inheriting secrets."""
    src_env = os.environ if base_env is None else base_env
    env: dict[str, str] = {
        "PATH": src_env.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
        "HOME": str(work_dir),
        "TZ": "Europe/Bucharest",
        "PYTHONHASHSEED": "0",
        "DMARKET_DATA_DIR": str(data_dir),
        "DRY_RUN": "true",
        "TRADE_LOCK_HOURS": "168",
        "PRICE_HISTORY_RECORDING_ENABLED": "true" if mode in M1_FAMILY else "false",
        "SEASONAL_TIMING_ENABLED": "false" if mode == "M1-S0" else "true",
    }
    for flag in ALGO_MODES.get(mode, ()):
        env[flag] = "true"
    for locale_key in ("LANG", "LC_ALL"):
        if locale_key in src_env:
            env[locale_key] = src_env[locale_key]
    return env


def _prepare_isolated_workdir(
    work_dir: Path,
    events_source: Path | None,
    clear_events: bool,
    mode: str,
) -> Path:
    """Prepare temp data_dir and apply isolated env vars before src imports."""
    data_dir = work_dir / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    events_dst = data_dir / "cs2_events.json"
    if clear_events:
        events_dst.write_text("[]", encoding="utf-8")
    elif events_source is not None and events_source.exists():
        shutil.copyfile(events_source, events_dst)
    else:
        events_dst.write_text("[]", encoding="utf-8")

    os.chdir(work_dir)
    isolated = build_isolated_env(work_dir, data_dir, mode=mode)
    for k in list(os.environ.keys()):
        if k not in isolated:
            os.environ.pop(k, None)
    os.environ.update(isolated)
    return data_dir


def _verify_post_import_isolation() -> list[str]:
    """Verify no secret env names, no Config secret key, DRY_RUN=True, and patched vault."""
    present = sorted(name for name in SECRET_ENV_NAMES if name in os.environ)
    if present:
        sys.stderr.write(f"ISOLATION_ERROR: secret env names present: {present}\n")
        raise SystemExit(2)

    from src.config import Config

    if Config.DMARKET_SECRET_KEY is not None:
        sys.stderr.write("ISOLATION_ERROR: Config.DMARKET_SECRET_KEY is not None\n")
        raise SystemExit(3)
    if Config.DRY_RUN is not True:
        sys.stderr.write("ISOLATION_ERROR: Config.DRY_RUN is not True\n")
        raise SystemExit(4)

    vault_mod = sys.modules.get("src.utils.vault")
    if vault_mod is not None and getattr(vault_mod, "load_dotenv", None) is not _noop_load_dotenv:
        sys.stderr.write("ISOLATION_ERROR: src.utils.vault.load_dotenv was not patched\n")
        raise SystemExit(5)

    return present


def _compute_title_inversion_stats(
    timeline: list[tuple[int, dict[str, Any]]],
) -> tuple[dict[str, float], dict[str, int]]:
    """Compute per-title tick count and share of ticks with ask < bid (P2)."""
    totals: dict[str, int] = {}
    inverted_counts: dict[str, int] = {}
    for _, quotes in timeline:
        for title, q in quotes.items():
            totals[title] = totals.get(title, 0) + 1
            if q.best_ask < q.best_bid:
                inverted_counts[title] = inverted_counts.get(title, 0) + 1
    shares = {
        title: round(inverted_counts.get(title, 0) / totals[title], 6)
        for title in sorted(totals.keys())
    }
    counts = {title: totals[title] for title in sorted(totals.keys())}
    return shares, counts


def run_isolated(
    snapshots_dir: Path,
    output_json: Path,
    mode: str,
    start_balance: float,
    min_run_id: int,
    warmup_end_ts: int = 1792673400,
    events_source: Path | None = None,
    titles: list[str] | None = None,
    real_sleep: bool = False,
    buy_inverted: bool = True,
    collected_dir: Path | None = None,
    no_capital_limit: bool = False,
    window_start_ts: int | None = None,
    window_end_ts: int | None = None,
    visibility: str = "end",
) -> dict[str, Any]:
    """Run one backtest in an isolated temporary directory without touching repo data/."""
    repo_root = Path(__file__).resolve().parent.parent
    if str(repo_root) not in sys.path:
        sys.path.insert(0, str(repo_root))

    clear_events = mode == "M1-E3"
    default_events = repo_root / "data" / "cs2_events.json"
    src_events = events_source if events_source is not None else default_events

    with tempfile.TemporaryDirectory(prefix="bt4_run_") as tmp:
        work_dir = Path(tmp)
        _install_dotenv_guards()
        data_dir = _prepare_isolated_workdir(work_dir, src_events, clear_events=clear_events, mode=mode)
        calendar_sha256 = hashlib.sha256((data_dir / "cs2_events.json").read_bytes()).hexdigest()

        from backtest.engine import (
            DECK_PROFILE_2026_12_06,
            DECK_PROFILE_NAME,
            BacktestConfig,
            SleepTracker,
            run_backtest,
        )
        from backtest.snapshots import (
            DEFAULT_WINDOW_END_TS,
            DEFAULT_WINDOW_START_TS,
            load_snapshots_from_dir,
        )

        present_secrets = _verify_post_import_isolation()

        timeline = load_snapshots_from_dir(
            snapshots_dir,
            min_run_id=min_run_id,
            start_ts=DEFAULT_WINDOW_START_TS if window_start_ts is None else window_start_ts,
            end_ts=DEFAULT_WINDOW_END_TS if window_end_ts is None else window_end_ts,
        )
        if not timeline:
            raise SystemExit("No ticks inside the window: check --min-run-id and the window of this dataset")
        title_inversion_share, title_tick_count = _compute_title_inversion_stats(timeline)
        from backtest.collected_data import load_collected_dir

        bt_cfg = BacktestConfig(
            start_balance_usd=start_balance,
            warmup_end_ts=warmup_end_ts,
            price_history_recording_enabled=(mode in M1_FAMILY),
            seasonal_timing_enabled=(mode != "M1-S0"),
            tracked_titles=titles or [],
            mode=mode,
            config_overrides=dict(DECK_PROFILE_2026_12_06),
            history_index=True,
            batch_decision_log=True,
            inline_db=True,
            native_hmm=mode in ALGO_MODES,  # the only modes that train the HMM
            buy_inverted=buy_inverted,
            no_capital_limit=no_capital_limit,
            collected=(
                load_collected_dir(collected_dir, min_run_id=min_run_id, visibility=visibility)[:2]
                if collected_dir
                else None
            ),
        )
        sleep_tracker = SleepTracker(
            fast_sleep=not real_sleep,
            max_calls_per_tick=20_000,
            repo_root=repo_root,
        )
        sleep_tracker.install()
        try:
            result = asyncio.run(run_backtest(timeline, bt_cfg, sleep_tracker=sleep_tracker))
        finally:
            sleep_tracker.uninstall()
        if no_capital_limit:
            from backtest.signal_metrics import attach_market_returns

            attach_market_returns(result["closed_trades"], timeline)
        result.update(sleep_tracker.summary())

        # Re-verify after run_backtest (in case lazy imports touched vault/dotenv)
        present_secrets = _verify_post_import_isolation()
        from src.config import Config

        default_titles = list(type(Config).model_fields["TRACKED_TITLES"].default or [])
        applied_titles = result.pop("applied_titles", [])
        result["dotenv_calls"] = _DOTENV_CALLS
        result["config_profile"] = DECK_PROFILE_NAME
        result["env_secret_names_present"] = present_secrets
        result["python_version"] = platform.python_version()
        result["tz"] = os.environ.get("TZ", "")
        result["calendar_sha256"] = calendar_sha256
        result["tracked_titles_count"] = len(applied_titles)
        result["tracked_titles_sha256"] = hashlib.sha256(
            "\n".join(applied_titles).encode("utf-8")
        ).hexdigest()
        result["default_tracked_titles_count"] = len(default_titles)
        result["default_tracked_titles_intersection"] = len(set(default_titles) & set(applied_titles))
        result["title_inversion_share"] = title_inversion_share
        result["title_tick_count"] = title_tick_count

    output_json.parent.mkdir(parents=True, exist_ok=True)
    output_json.write_text(json.dumps(result, sort_keys=True, indent=2), encoding="utf-8")
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run isolated backtest v2")
    parser.add_argument("--snapshots-dir", type=Path, required=True)
    parser.add_argument("--output-json", type=Path, required=True)
    parser.add_argument("--mode", required=True, choices=["M0", "M1", "M1-E3", "M1-S0", *ALGO_MODES])
    parser.add_argument("--start-balance", type=float, default=None)
    parser.add_argument("--min-run-id", type=int, required=True)
    parser.add_argument("--warmup-end-ts", type=int, default=1792673400)
    parser.add_argument("--titles-json", type=Path, default=None)
    parser.add_argument(
        "--real-sleep",
        action="store_true",
        help="Disable O4 fast-sleep substitution (for equivalence tests only).",
    )
    parser.add_argument(
        "--collected-dir",
        type=Path,
        default=None,
        help="Collected sales_/fees_/run_ files (collector 1.3). Without it: no sales, default fee.",
    )
    parser.add_argument(
        "--no-buy-inverted",
        action="store_true",
        help="O3b: no purchasable offer on inverted ticks (ask < bid)",
    )
    parser.add_argument(
        "--no-capital-limit",
        action="store_true",
        help="Signal test: money rules never decide (engine.NO_CAPITAL_CONFIG). Excludes --start-balance.",
    )
    parser.add_argument("--window-start-ts", type=int, default=None, help="Default: the first dataset")
    parser.add_argument("--window-end-ts", type=int, default=None, help="Default: the first dataset")
    parser.add_argument("--visibility", choices=["end", "start"], default="end",
                        help="When collected sales and fees become known: end or start of their run")
    args = parser.parse_args(argv)
    if args.no_capital_limit == (args.start_balance is not None):
        parser.error("give either --start-balance or --no-capital-limit")

    titles = None
    if args.titles_json is not None:
        titles = json.loads(args.titles_json.read_text(encoding="utf-8"))

    run_isolated(
        snapshots_dir=args.snapshots_dir,
        output_json=args.output_json,
        mode=args.mode,
        start_balance=args.start_balance or 0.0,  # not used with --no-capital-limit
        warmup_end_ts=args.warmup_end_ts,
        min_run_id=args.min_run_id,
        titles=titles,
        real_sleep=args.real_sleep,
        buy_inverted=not args.no_buy_inverted,
        collected_dir=args.collected_dir,
        no_capital_limit=args.no_capital_limit,
        window_start_ts=args.window_start_ts,
        window_end_ts=args.window_end_ts,
        visibility=args.visibility,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
