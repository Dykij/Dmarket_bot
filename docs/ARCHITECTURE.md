# DMarket Bot — Architecture (v18.0)

Current as of 2026-11-28 (HEAD `3a1174d`), dead-code removal 2026-12-02 (`58fc474`). Changes: `CHANGELOG.md`.

## Current State (2026-11-28)

- **Entry points:** `src/__main__.py` (`python -m src`), `src/collector/obi_collector.py` (snapshot collector `VERSION = "1.2"`, `src/collector/obi_collector.py:33`).
- **Core modules:** `SnipingLoop` (`src/core/target_sniping/core.py:49`), `DMarketAPIClient` (`src/api/dmarket_api_client/core.py:133`), `PriceHistoryDB` (`src/db/price_history/core.py:54`), `ProfitTrackerDB` (`src/db/profit_tracker.py:13`), `set_commands` (`src/telegram/control_bot/lifecycle.py:30`), `obi_collector` (`src/collector/obi_collector.py:1`).
- **Endpoints and rate limits:** `EndpointRateLimiter` (`src/api/dmarket_api_client/rate_limiter.py:80-103`) with `SAFETY_MARGIN = 0.5` and adaptive bounds `0.3–0.7` (`ADAPTIVE_MARGIN_MIN = 0.3`, `ADAPTIVE_MARGIN_MAX = 0.7`); limits in `rate_limiter.py:90-99`: `/marketplace-api/v2/offers` (`10.0` RPS), `/marketplace-api/v1/aggregated-prices` (`10.0` RPS), `/exchange/v1/customized-fees` (`6.0` RPS), `/trade-aggregator/v1/last-sales` (`6.0` RPS), `/marketplace-api/v1/fee` (`110.0` RPS), `DEFAULT_LIMIT = 20.0` RPS.
- **Fees:** `FEE_RATE = 0.05`, `TARGET_FEE_RATE = 0.025`, `WITHDRAWAL_FEE_RATE = 0.0` (`src/config.py:42-44`); `VERIFIED_DMARKET_FEE_RATE = 0.05` (`src/utils/fee_utils.py:28,39-74`; метка `VERIFIED` в `fee_utils` не подтверждена источником DMarket; в решениях используется 5%). Observe-only fee schedule parser: `FeeSchedule` (`src/utils/fee_schedule.py:20-45`) reading `GET /exchange/v1/customized-fees` (`src/api/dmarket_api_client/market.py:162-211`); живое наблюдение Ф5.1 (решение владельца) — `defaultFee` 10%, `reducedFees` 2% по списку названий, меняется ежедневно (к решениям не подключено).
- **Signing:** Pure-Python PyNaCl Ed25519 `SigningKey` (`src/api/dmarket_api_client/core.py:48,330-354`).
- **Databases:** `dmarket_state.db` (OLTP) and `dmarket_history.db` (OLAP) in `src/db/price_history/core.py:4-6`; `dmarket_trading.db` in `src/db/profit_tracker.py:14`.
- **Telegram commands:** 19 menu commands registered in `set_commands` (`src/telegram/control_bot/lifecycle.py:33-51`: `/start`, `/start_bot`, `/stop_bot`, `/panic`, `/balance`, `/status`, `/inventory`, `/profits`, `/portfolio`, `/daily`, `/analyze`, `/sell`, `/sell_item`, `/prices`, `/test`, `/settings`, `/clock`, `/refresh`, `/help`), plus command routers `/pnl`, `/shadow`, `/liquidate`, `/cancel`, `/chart` (`src/telegram/control_bot/commands/`).
- **DRY_RUN:** `True` by default (`src/config.py:236,240-242`).
- **Collector:** `src/collector/obi_collector.py` (`VERSION = "1.2"`, `CHUNK = 100`, `src/collector/titles_v1.txt` — 300 titles, 300s interval, `.github/workflows/obi-data-collection.yml`, exports to `data` branch via `src/collector/export_data.sh`; 6-week `DRY_RUN` test 2026-10-08 to ~2026-11-19 found no economically significant signal, owner decision).
- **Python runtime:** `.venv` Python 3.14.8; Docker runtime `python:3.13-slim` (`Dockerfile:44`).
- **Clock:** `src/utils/clock.py` — единый подменяемый источник времени (`now_ts`, `monotonic_ts`, `now_utc`, `now_local`, `today_date`, `set_now`, `clear`, `frozen`) для бэктеста; без подмены делегирует напрямую системным часам (`time.time`, `time.monotonic`, `datetime.now`, `date.today`) в момент вызова.
- **Price history recording:** `CycleOrchestrator._maybe_record_price_history` → `PriceHistoryDB.record_prices_batch` (`src/db/price_history/history.py`) пишет `best_ask > 0` из `ctx.agg_prices` (`source='dmarket'`, `recorded_at = clock.now_ts()`) не чаще `Config.PRICE_HISTORY_RECORD_INTERVAL_SEC` (300 с) за флагом `Config.PRICE_HISTORY_RECORDING_ENABLED = False` (выключено по умолчанию; включение — только по итогам бэктеста).

## Overview

The DMarket Bot v18.0 is an **Order Book Imbalance (OBI) Demand-Based Trading System** for CS2 skins on the DMarket marketplace. 204 Python modules across 15+ packages, 30+ quantitative algorithms, 16 microstructure filters.

Key architectural properties:
- **Primary signal**: OBI/OFI/Queue Imbalance (Gould & Bonart 2016, Cont et al. 2014)
- **Data source**: DMarket aggregated prices only (bid_count, ask_count, best_bid, best_ask)
- **6-stage cycle pipeline**: Prepare → Scan → Prefetch → Evaluate → Execute → Postprocess
- **16 active filters**: Spread entropy, PVC, dynamic liquidity, time filter, OBI risk-gate, OFI momentum, Z-score, peak avoidance, dynamic stop-loss, Kelly+OFI, GARCH+PVC, HMM+VPIN, Hawkes+entropy, demand expansion, targets-by-title

## Signal Sources v18

| Source | Status | Used By | Notes |
|--------|--------|---------|-------|
| DMarket aggregated prices | **PRIMARY** | demand_strategy, filter | bid_count, ask_count, best_bid, best_ask |
| DMarket targets-by-title | **ACTIVE** | demand_strategy | Direct demand signal (buy orders) |

**Ранее:** внешние оракулы (`multi_source_oracle.py`, `csfloat_oracle.py`, `steam_oracle.py`, `waxpeer_oracle.py`) → заменено на DMarket-only логику (`agg_prices` в `filter.py`, `resale_prod.py`, `resale_pipeline.py`) в `2b8dcc0` (2026-08-05; архивация в `8e793a9` 2026-08-03, `WITHDRAWAL_FEE_RATE=0.0` в `25aad53` 2026-11-21, очистка остаточных комментариев и `*_API_KEY` в `cb70b75`–`36de495` 2026-11-25–2026-11-26). **Причина:** стратегия работает строго внутри DMarket по стакану OBI/OFI (решение владельца). **Подробности:** `CHANGELOG.md`, записи 2026-08-05 и 2026-11-26.

## Reachability Table v18

### algo_pack

| Module | Callers | Status |
|--------|---------|--------|
| ewma | 5 | **ACTIVE** |
| hawkes | 2 | **ACTIVE** |
| bayesian_stats | 1 | **ACTIVE** |
| hmm_regime | 1 | **ACTIVE** |
| trend_strength | 1 | **ACTIVE** |
| regime_detector | 3 | **ACTIVE** |
| pair_trading | 0 | UNUSED (one-asset strategy) |
| sell_optimizer | 0 | ORPHANED (candidate for list_price optimization) |
| spread_optimizer | 0 | ORPHANED |
| info_theory | 0 | ORPHANED |
| thompson_sampling | 0 | ORPHANED |
| sliding_window | 0 | ORPHANED |

**Ранее:** в таблице были `vpin` (помечен ACTIVE, хотя импортёров 0), `garch`, `ou_process` (ORPHANED), `event_driven` (UNUSED) → файлы удалены в `58fc474` (2026-12-02). **Причина:** недостижимы из точек входа (ast-граф импортов, 0 импортёров). Боевой VPIN — `compute_vpin` из пакета `src/analysis/microstructure/`.

### microstructure (4 modules)

| Module | Callers | Status |
|--------|---------|--------|
| obi | 4 | **ACTIVE** |
| signals | 4 | **ACTIVE** |
| volatility | 4 | **ACTIVE** |
| volume | 3 | **ACTIVE** |

## System Architecture

```
┌──────────────────────────────────────────────────────────────────┐
│                    DMarket Bot v16.2                              │
│                                                                  │
│  ┌────────────┐  ┌─────────────┐                                │
│  │ Aggregated │  │ Price-Range │                                │
│  │ Prices API │  │ Scanner     │                                │
│  │ (DMarket)  │  │ (500 items) │                                │
│  └─────┬──────┘  └──────┬──────┘                                │
│        │                │                                       │
│        └────────────────┘                                       │
│                        ↓                                        │
│  ┌────────────────────────────────────────────────────────────┐ │
│  │ 6-Stage Cycle Pipeline (CycleOrchestrator)                 │ │
│  │                                                            │ │
│  │  1. Prepare   — balance, state reconciliation              │ │
│  │  2. Scan      — aggregated prices, cheapest listings       │ │
│  │  3. Prefetch  — bulk fees (customized-fees), pump detect   │ │
│  │  4. Evaluate  — 30+ filters, Kelly, value detection        │ │
│  │  5. Execute   — slippage check + buy                       │ │
│  │  6. Postproc  — auto-resale, reprice, telemetry            │ │
│  └────────────────────────────────────────────────────────────┘ │
│                        ↓                                        │
│  ┌────────────────────────────────────────────────────────────┐ │
│  │ Execution: PATCH /exchange/v1/offers-buy                   │ │
│  │ → POST /marketplace-api/v2/offers:batchCreate (resale)     │ │
│  └────────────────────────────────────────────────────────────┘ │
└──────────────────────────────────────────────────────────────────┘
```

## Project Structure

```
src/
├── __main__.py                    # Entry point
├── config.py                      # Pydantic BaseSettings (~415 lines)
├── inventory_manager.py           # DMarket inventory sync
│
├── core/                          # Application infrastructure + trading engine
│   ├── target_sniping/            # MAIN TRADING LOOP (20+ mixin files)
│   │   ├── core.py                # SnipingLoop — main class, 10 mixins
│   │   ├── cycle_orchestrator.py  # 6-stage pipeline orchestration
│   │   ├── filter.py              # Candidate filtering (30+ checks)
│   │   ├── filter_evaluator.py    # Per-candidate evaluation logic
│   │   ├── microstructure_pipeline.py  # OBI/OFI/VWAP/VPIN/Hawkes/Bollinger/DEMA/MACD/Hurst
│   │   ├── validations.py         # Standalone validation checks (520 lines)
│   │   ├── ranking.py             # Spread ranking + regime + trend
│   │   ├── pricing.py             # Price calculations (float, pattern, fade)
│   │   ├── execution.py           # Buy execution + slippage check
│   │   ├── position_guard.py      # Fee-aware stop-loss/take-profit
│   │   ├── scanner.py             # Market scanner + DOM cache
│   │   ├── resale.py              # Resale mixin (DRY/PROD routing)
│   │   ├── resale_prod.py         # Production resale + A-S pricing
│   │   ├── resale_dry.py          # DRY_RUN resale simulation
│   │   ├── telemetry.py           # Health/equity telemetry
│   │   ├── sticker_cache.py       # Two-tier sticker evaluation
│   │   ├── underpriced.py         # DMarket underpriced detection
│   │   └── scheduler.py           # Cycle scheduling + error recovery
│   ├── application.py             # Application facade
│   ├── autonomous_scanner.py      # Main bot runner with retry/backoff
│   ├── daily_briefing.py          # Daily P&L + risk report
│   ├── event_shield.py            # Event-driven trading shield
│   ├── supply_tracking.py         # Supply monitoring
│   ├── limit_orders.py            # Limit order management
│   ├── live_shadow.py             # Shadow trading engine
│   ├── shadow_engine.py           # Shadow/Paper trading engine
│   ├── config_manager.py          # Runtime config reloader
│   └── ...
│
├── analysis/                      # Market microstructure + quantitative algorithms
│   ├── algo_pack/                 # algorithm modules (see Reachability Table)
│   │   ├── hmm_regime.py          # HMM 4-state regime detection
│   │   ├── pair_trading.py        # Pair trading (cointegration)
│   │   ├── info_theory.py         # Information theory (entropy, MI)
│   │   ├── hawkes.py              # Hawkes process (frenzy detection)
│   │   ├── ewma.py                # EWMA + DEMA/TEMA/MACD
│   │   ├── bayesian_stats.py      # Bayesian Kelly + confidence-weighted
│   │   ├── regime_detector.py     # Markov regime + Hurst
│   │   ├── sell_optimizer.py      # Ternary search optimal sell
│   │   ├── trend_strength.py      # LIS trend detection
│   │   ├── sliding_window.py      # O(1) min/max deque
│   │   └── thompson_sampling.py   # Thompson Sampling A/B testing
│   ├── microstructure/            # OBI, signals, volume, volatility
│   ├── seasonal.py                # Seasonal timing multipliers
│   └── orderbook.py               # Orderbook gap analysis
│
├── analytics/                     # Price analytics, backtester, knowledge base
│   ├── price_analytics/           # Indicators, trends, liquidity
│   ├── backtester/                # Walk-forward engine, strategies, metrics
│   ├── historical_data/           # PricePoint/PriceHistory models (backtester input)
│   ├── filler_tracker.py          # Trade-up filler demand
│   ├── rare_valuation.py          # Rare skin valuation
│   ├── stickers_evaluator.py      # Sticker combo premium
│   └── self_reflection.py         # Adaptive parameter tuning
│
├── api/                           # DMarket API client + parsing
│   ├── dmarket_api_client/        # DMarket Trading API v2 (mixin-based)
│   │   ├── core.py                # Ed25519 signing, rate limiting
│   │   ├── market.py              # POST /marketplace-api/v1/aggregated-prices, GET /exchange/v1/customized-fees
│   │   ├── account.py             # GET /marketplace-api/v2/user/inventory
│   │   ├── offers.py              # batchCreate/batchUpdate/batchDelete
│   │   ├── targets.py             # PATCH /exchange/v1/offers-buy (target methods removed in `58fc474`)
│   │   ├── fees.py                # Fee calculation
│   │   ├── rate_limiter.py        # EndpointRateLimiter
│   │   ├── backoff.py             # Circuit breaker
│   │   └── exceptions.py          # API exceptions
│   ├── candle_builder.py          # OHLCV candle construction
│   └── dmarket_parser.py          # Response parsing (Python)
│
├── risk/                          # Risk management (14 modules)
│   ├── risk_manager.py            # Central risk orchestrator
│   ├── price_validator.py         # Arbitrage profit validation
│   ├── pump_detector.py           # FOMO/pump detection
│   ├── liquidity_manager.py       # Liquidity-aware position sizing
│   ├── fatal_errors.py            # Error classification
│   ├── error_reporter.py          # Unified error reporting
│   ├── security_auditor.py        # Secret leak detection
│   ├── circuit_breaker_manager.py # Circuit breaker state
│   ├── concentration_risk.py      # Portfolio concentration
│   └── ...
│
├── db/                            # SQLite persistence (4 databases, 19 tables)
│   ├── price_history/             # State + History DBs (mixin-based, 9 mixins)
│   │   ├── core.py                # Connection management, WAL, migrations
│   │   ├── history.py             # Price history queries
│   │   ├── inventory.py           # Virtual inventory CRUD
│   │   ├── analytics_logs.py      # Analytics logging
│   │   ├── targets.py             # Active targets persistence
│   │   ├── asset_status.py        # Trade protection tracking
│   │   ├── low_fee.py             # Low-fee item tracking
│   │   ├── state.py               # Scanning state persistence
│   │   └── pump_blacklist.py      # Pump blacklist
│   └── profit_tracker.py          # Trading DB (trades + daily P&L)
│
├── strategies/                    # Trading strategies
│   ├── base.py                    # BaseStrategy abstract class
│   ├── almgren_chriss.py          # Optimal execution trajectory
│   ├── twap.py                    # Time-Weighted Average Price
│   └── market_maker.py            # Market making
│
├── telegram/                      # Telegram bot interface
│   ├── notifier.py                # Async notification sender
│   └── control_bot/               # Full Telegram bot (15 files)
│
├── models/                        # Data models (msgspec + dataclasses)
├── types/                         # Protocol types for mixin composition
├── monitoring/                    # Prometheus metrics
├── utils/                         # Vault, health server, charts, etc.
├── reflexion/                     # State/Snapshot with rollback
├── sandbox/                       # Bash sandbox
├── cot_audit/                     # Chain-of-thought audit
└── integration/                   # Agent facade (unified interface)
```

## Data Flow Pipeline & Module Boundaries

```mermaid
flowchart TD
    API[DMarket API] -->|Raw JSON| Parser[dmarket_parser.py (Python)]
    Parser -->|Parsed Data| AggDict[aggregated_prices dict]
    AggDict -->|Prices| Filter[filter.py]
    
    subgraph Target Sniping Core
        Filter -->|has_intra_spread, velocity gate| Strategy[demand_strategy.py]
        Strategy -->|OBI/OFI| Risk[risk_manager.py]
        Risk -.->|pre/post trade checks| Exec
        Strategy -->|Approved Offers| Exec[execution.py]
        Exec -->|buy| API
    end

    Exec -->|Trade Results| Orch[cycle_orchestrator.py]
    Orch -->|оркестрация| DB[price_history/core.py]
    DB -->|persistence| SQLite[(SQLite)]
```

### Module Boundaries & Data Handled

| Module | Purpose | Key Data Handled (Reads/Writes) |
|---|---|---|
| **DMarket API** | External marketplace endpoints | JSON responses containing `best_bid` / `best_ask` |
| **dmarket_parser.py** | JSON parsing (Python) | Reads raw JSON/dict, outputs Python dicts (`best_bid`, `best_ask`) |
| **aggregated_prices** | In-memory cache | Holds current parsed prices (`best_bid`, `best_ask`) |
| **filter.py** | Pre-trade filtering | Reads `best_bid`/`best_ask`, filters via `has_intra_spread`, `velocity gate` |
| **demand_strategy.py** | OBI/OFI logic & selection | Reads filtered prices, outputs target items to snipe |
| **execution.py** | API execution (buy, batch) | Reads targets, calls API, writes trade results to orchestrator |
| **risk_manager.py** | Safety gates | Binary pass/block on pre-trade, halts on post-trade limits |
| **cycle_orchestrator.py**| Orchestration | Reads trade results, orchestrates cycles and persistence |
| **price_history/core.py**| Persistence layer | Writes successful trades and analytics to DB |

### Technical Boundaries & Crossings
- **Network (sync/async) → Application**: `DMarket API` interactions are wrapped via HTTP clients returning payloads that enter the synchronous or asynchronous processing pipeline.
- **Memory → DB**: `cycle_orchestrator.py` hands off results to `price_history/core.py`, moving data from transient memory (dict lists) to persistent SQLite storage.

## Known & Fixed Bugs (Historical Record)

### `src/core/target_sniping` (Execution)
- **Tracking by Title (72e25da)**: Purchases were tracked by `title` instead of `offerId`. Batch failures with identical titles recorded false successes. Fixed by using unique `offerId`.
- **TxFailed + dmOffersStatus (67f3124)**: When whole transaction failed (`TxFailed`), code still parsed sub-offers as "started" = true, recording false positives. Fixed by failing whole batch on `TxFailed`.
- **Slippage Fallback (50edab6)**: Fallback to `current_listings[0]` allowed wrong prices to slip through. Fixed via fail-closed (`return None`).
- **DRY_RUN Risk Code**: `adjusted_size_usd` continuous-math soft adjustments have no effect in PROD, as assets are indivisible and PROD `pre_trade_check` is a binary block.

## Filter Pipeline (30+ stages)

```
Pre-validation     — title/itemId/price check, duplicate, locked, min price
Bait detection     — suspicious listing patterns
Budget & balance   — effective_balance check
Dynamic price cap  — max($5 floor, effective_balance × 10%)
Risk gate          — drawdown freeze, daily loss, pump blacklist
Kelly sizing       — Bayesian + EWMA adaptive (Half Kelly 50%)
Microstructure     — OBI, OFI, VWAP, CVD, VPIN, adverse selection,
                     vol regime, roll spread, Hawkes, Bollinger, DEMA,
                     MACD, Hurst, HMM, slippage-at-risk, volume profile
Liquidity gate     — minimum liquidity threshold
Crash detection    — market crash signals
Wash trading       — wash trade pattern detection
Volatility         — volatility validation
Order book depth   — depth analysis
Spread gate        — intra-spread (DMarket-internal only; **Ранее:** oracle-валидация в `filter.py` → заменено на DMarket `agg_prices` в `2b8dcc0` 2026-08-05; комментарии обновлены в `cb70b75` 2026-11-25)
List price calc    — DMarket best_bid / Avellaneda-Stoikov
Value detection    — float premium, dirty BS, filler demand,
                     pattern/phase, sticker value, float-date
Min margin check   — list_price < 1.02 × base → reject
Fee evaluation     — buy + sell + withdrawal fees
Saturation         — max same-item holdings
Lock-aware cap     — ≤80% capital in trade-lock
Composite score    — reject if < 0.2
```

## API Endpoints (Verified)

| Operation | Method | Endpoint | File |
|-----------|--------|----------|------|
| **Buy (instant)** | PATCH | `/exchange/v1/offers-buy` | `targets.py` (`buy_items`) |
| **Sell (batch)** | POST | `/marketplace-api/v2/offers:batchCreate` | `offers.py:62` |
| **Reprice (batch)** | POST | `/marketplace-api/v2/offers:batchUpdate` | `offers.py:83` |
| **Cancel (batch)** | POST | `/marketplace-api/v2/offers:batchDelete` | `offers.py:97` |
| **Aggregated prices** | POST | `/marketplace-api/v1/aggregated-prices` | `market.py:69` |
| **Customized fees** | GET | `/exchange/v1/customized-fees` | `market.py:167` |
| **User offers** | GET | `/exchange/v1/user-offers` | `offers.py` |
| **Closed offers** | GET | `/marketplace-api/v1/user-offers/closed` | `offers.py` |
| **User inventory** | GET | `/marketplace-api/v2/user/inventory` | `account.py:136` |

## External Oracles History

**Ранее:** внешние оракулы (`multi_source_oracle.py`, `csfloat_oracle.py`, `steam_oracle.py`, `waxpeer_oracle.py`) → перенесены в `8e793a9` (2026-08-03), удалены и заменены в торговом контуре (`filter.py`, `resale_prod.py`, `resale_pipeline.py`) на DMarket-only логику (`agg_prices`) в `2b8dcc0` (2026-08-05), с последующей очисткой `ORACLE_*`/остатков в `090fc78` (2026-08-05) и `cb70b75`–`36de495` (2026-11-25–2026-11-26). **Причина:** отказ от внешних оракулов, стратегия ограничена DMarket (решение владельца). **Подробности:** `CHANGELOG.md`, записи 2026-08-05 и 2026-11-26.

## Risk Management

| Instrument | Description |
|------------|-------------|
| Half Kelly (50%) | `f* = win_rate - (1 - win_rate) / win_loss_ratio` |
| Confidence-Weighted Kelly | Kelly with GARCH vol + HMM regime + entropy |
| Fee-Aware Stop-Loss | Includes sell fees in loss calculation |
| Fee-Aware Take-Profit | Includes sell fees in profit calculation |
| Drawdown Freeze | Stop buys at >15% drawdown from peak |
| Pump Detector | 15% spike/1h → 24h blacklist |
| Lock-Aware Cap | ≤80% capital in trade-lock |
| Capital Velocity | Min 0.5× turnover/week |
| HMM CRISIS Gate | Hard block all buys at CRISIS regime |
| Capital Ledger | Atomic balance reservation |
| State Reconciliation | Virtual vs real inventory sync |
| Portfolio Concentration | Collection + category + item limits |

## Execution Safety

| Control | Description |
|---------|-------------|
| Slippage Protection | Re-verify listing prices before buy; abort if >5% increase |
| Idempotency Keys | Not sent: spec v2.0.0 has no idempotency key (`tests/unit/test_no_client_order_id.py`). **Ранее:** `clientOrderId` = SHA256(item_id + price_cents)[:16] → removed in `672927e` (2026-11-21). |
| Inventory Cap | Cumulative tracking prevents intra-batch overspending |
| Circuit Breaker | Blocks requests when circuit is open (5 consecutive failures) |

## Execution Strategy

**Current (v12.3+):** Bot operates exclusively via **instant-buy** (`PATCH /exchange/v1/offers-buy`). This is the only active purchase path in the trading loop.

**Archived:** Target-based buying (limit orders via `batch_create_targets`/`batch_delete_targets`) was implemented in the DMarket API client but never integrated into the main trading loop. Related code (`limit_orders.py`, `check_stale_targets()`, legacy `DMarketAPI` client) archived to `trash/dead_code_2026_07_22/` for potential future use.

The API client (`src/api/dmarket_api_client/targets.py`) keeps only `buy_items()`. **Ранее:** it also had `batch_create_targets()`, `batch_delete_targets()` and `get_user_targets()` (this document said the last one was used by the Telegram control bot) → removed in `58fc474` (2026-12-02). **Причина:** 0 callers in `src/` and `scripts/` (scan 2026-12-02); `/marketplace-api/v1/user-targets` is not in spec v2.0.0.

---

## Key Files

| File | Purpose |
|------|---------|
| `src/core/target_sniping/core.py` | Main SnipingLoop (10 mixins) |
| `src/core/target_sniping/cycle_orchestrator.py` | 6-stage pipeline |
| `src/core/target_sniping/filter.py` | 30+ filter evaluation |
| `src/core/target_sniping/execution.py` | Buy execution + slippage check |
| `src/core/target_sniping/position_guard.py` | Fee-aware stop-loss/take-profit |
| `src/api/dmarket_api_client/targets.py` | PATCH /exchange/v1/offers-buy |
| `src/api/dmarket_api_client/offers.py` | Sell/reprice/cancel batch endpoints |
| `src/db/price_history/core.py` | SQLite connection, WAL, migrations |
| `src/risk/risk_manager.py` | Central risk orchestrator |
| `src/config.py` | All parameters (Pydantic BaseSettings) |

---

🦅 *DMarket Quantitative Engine | v16.2 Architecture | 2026-07-22*
