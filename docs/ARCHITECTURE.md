# DMarket Bot — Architecture (v16.2)

Current as of 2027-01-01 (HEAD `ee409ebd`). Changes: `CHANGELOG.md`.

## Current State (2027-01-01)

- **Entry points:** `src/__main__.py` (`python -m src`), the Telegram panel `src/telegram/__main__.py` and `src/telegram/control_bot/__main__.py` (`python -m src.telegram`), `src/collector/obi_collector.py` (snapshot collector `VERSION = "1.3"`, `src/collector/obi_collector.py:38`).
- **Core modules:** `SnipingLoop` (`src/core/target_sniping/core.py:50`), `DMarketAPIClient` (`src/api/dmarket_api_client/core.py:56`), `PriceHistoryDB` (`src/db/price_history/core.py:61`), `ProfitTrackerDB` (`src/db/profit_tracker.py:25`), `set_commands` (`src/telegram/control_bot/lifecycle.py:29`), `obi_collector` (`src/collector/obi_collector.py:1`).
- **Endpoints and rate limits:** `EndpointRateLimiter` (`src/api/dmarket_api_client/rate_limiter.py`) with `SAFETY_MARGIN = 0.5` and adaptive bounds `0.3–0.7` (`ADAPTIVE_MARGIN_MIN = 0.3`, `ADAPTIVE_MARGIN_MAX = 0.7`); limits in `ENDPOINT_LIMITS`: `/marketplace-api/v2/offers` (`10.0` RPS), `/exchange/v1/customized-fees` (`6.0` RPS), `/trade-aggregator/v1/last-sales` (`6.0` RPS), `DEFAULT_LIMIT = 20.0` RPS shared by all other methods, `aggregated-prices` and `offers:batch*` included. **Ранее:** у `aggregated-prices` был свой лимит 10 RPS (исправлено 2026-12-24). **Причина:** справка DMarket считает все остальные методы вместе.
- **Ранее:** ключ `/marketplace-api/v1/fee` (`110.0` RPS) → удалён 2026-12-10. **Причина:** пути нет в официальной спецификации Trading API v2.0.0 (https://docs.dmarket.com/v1/swagger.html, сверка 2026-12-10), вызывающих в `src/` нет.
- **Fees:** решения берут `get_sell_fee_rate(title, price)` (`src/utils/fee_utils.py:118`) из `customized-fees`; вне списка и при сбое `UNKNOWN_FEE_RATE = 0.10`. `Config.FEE_RATE = 0.05` в решениях не участвует (с 2026-12-16). `WITHDRAWAL_FEE_RATE = 0.0` (`src/config.py:44`).
- **Signing:** Pure-Python PyNaCl Ed25519 `SigningKey` (`src/api/dmarket_api_client/core.py:106,130,244-265`).
- **Databases:** `dmarket_state.db` (OLTP) and `dmarket_history.db` (OLAP) in `src/db/price_history/core.py:4-6`; `dmarket_trading.db` in `src/db/profit_tracker.py:26`.
- **DB concurrency (`history_conn`):** `_db_lock` is `threading.RLock()` (`src/db/price_history/core.py:99`); `get_recent_prices`, `get_avg_price`, `get_trade_history` (`src/db/price_history/history.py:51-53,61,150,313`) acquire `_db_lock` via `_history_lock_ctx()`; candidate price-history reads in `src/core/target_sniping/filter.py:327` run through `price_db.run_in_thread(price_db.get_recent_prices, ...)`. **Ранее:** `filter.py` (строки 439, 760 на момент `5c4abbfe`) читал через `loop.run_in_executor(None, price_db.get_recent_prices, ...)` без блокировки; `history.py` читал `history_conn` без блокировки (`_history_lock` не захватывался); `_db_lock` был обычным `threading.Lock` → заменено в `5c4abbfe` (2026-12-06). **Причина:** гонка при параллельных чтениях из `_evaluate_candidate` вызывала исключения и неверные/усечённые результаты, а также недетерминизм бэктеста; тест `tests/unit/test_price_history_race.py`.
- **Telegram commands:** 25 menu commands registered in `set_commands` (`src/telegram/control_bot/lifecycle.py`): `/start`, `/start_bot`, `/stop_bot`, `/panic`, `/balance`, `/status`, `/inventory`, `/profits`, `/portfolio`, `/daily`, `/analyze`, `/sell`, `/sell_item`, `/liquidate`, `/prices`, `/chart`, `/pnl`, `/test`, `/settings`, `/clock`, `/refresh`, `/cancel`, `/help`, `/errors`, `/notify`; `/shadow` works but is not in the menu. The texts are in Russian. Every request of the panel goes through the layers of `outgoing.py`: refused markup, length, a second copy of the panel (409). **Ранее:** 19 в меню, `/pnl`, `/shadow`, `/liquidate`, `/cancel`, `/chart` работали только при ручном вводе (2026-12-22).
- **DRY_RUN:** `True` by default (`src/config.py:241,245-247`).
- **Collector:** `src/collector/obi_collector.py` (`VERSION = "1.3"`, `CHUNK = 100`, `src/collector/titles_v1.txt` — 300 titles, 300s interval, `.github/workflows/obi-collector.yml`, exports to `data-v2` branch via `src/collector/export_data.sh`; 6-week `DRY_RUN` test 2026-10-08 to ~2026-11-19 on `1.2` found no economically significant signal, owner decision; collection of `data-v2` runs until 2027-02-17 00:00 UTC).
- **Python runtime:** `.venv` Python 3.14.8; Docker runtime `python:3.13-slim` (`Dockerfile:44`), x86_64 and ARM64. Services, memory, health check, volumes: [deployment.md](deployment.md). **Ранее:** `rustup` и `maturin` в builder → удалено без замены в `7f2bc37`.
- **Clock:** `src/utils/clock.py` — единый подменяемый источник времени (`now_ts`, `monotonic_ts`, `now_utc`, `now_local`, `today_date`, `set_now`, `clear`, `frozen`) для бэктеста; без подмены делегирует напрямую системным часам (`time.time`, `time.monotonic`, `datetime.now`, `date.today`) в момент вызова.
- **Price history recording:** `CycleOrchestrator._maybe_record_price_history` → `PriceHistoryDB.record_prices_batch` (`src/db/price_history/history.py`) пишет `best_ask > 0` из `ctx.agg_prices` (`source='dmarket'`, `recorded_at = clock.now_ts()`) по каждому названию не чаще `Config.PRICE_HISTORY_RECORD_INTERVAL_SEC` (300 с) за флагом `Config.PRICE_HISTORY_RECORDING_ENABLED = False` (выключено по умолчанию; в `docker-compose.vps.yml` включено, там только симуляция; для реальной торговли — по итогам бэктеста).
- **Цены вне `TRACKED_TITLES`:** `_stage_scan` дозапрашивает цены купленных предметов (`_fetch_prices_of_held_items`) и предметов из дополнительных поисков (`_add_prices_of_found_items`): без цены найденный предмет отбрасывается, а купленный не выставляется и не проверяется на убыток. Цены купленных идут только в `_current_agg_prices` (продажа, стоп-лосс): `ctx.agg_prices` — ещё и список названий для покупки.

## Overview

The DMarket Bot v16.2 is a **bid/ask spread trading system** for CS2 skins on the DMarket marketplace: it buys only when the best bid is above the best ask by the sell fee plus the margin. 153 Python modules in `src/`. Most quantitative algorithms belong to the microstructure pipeline, which is off by default (`STRICT_MICROSTRUCTURE_FILTERS=False`).

Key architectural properties:
- **Entry condition**: the spread gate of the [Trading Cycle](#trading-cycle); OBI/OFI/Queue Imbalance (Gould & Bonart 2016, Cont et al. 2014) neither start nor stop a buy
- **Data source**: DMarket aggregated prices only (bid_count, ask_count, best_bid, best_ask)
- **6-stage cycle pipeline**: Prepare → Scan → Prefetch → Evaluate → Execute → Postprocess
- **Demand score only** (does not affect a buy): spread entropy, PVC, dynamic liquidity, OBI risk-gate, OFI momentum, Z-score, peak avoidance. **Off by default**: HMM, VPIN, Hawkes. GARCH is not in the code

## Signal Sources v18

| Source | Status | Used By | Notes |
|--------|--------|---------|-------|
| DMarket aggregated prices | **PRIMARY** | filter, validations, demand_strategy | bid_count, ask_count, best_bid, best_ask |
| DMarket targets-by-title | **ACTIVE** (2026-12-24: `get_ordinary_bid`) | `src/core/target_sniping/crossed_bids.py` | Лучшая заявка, под которую подходит любой экземпляр. Запрашивается, только если `best_bid` выше `best_ask`; заявки на особый float, паттерн или фазу не считаются |

**Ранее:** внешние оракулы (`multi_source_oracle.py`, `csfloat_oracle.py`, `steam_oracle.py`, `waxpeer_oracle.py`) → заменено на DMarket-only логику (`agg_prices` в `filter.py`, `resale_prod.py`, `resale_pipeline.py`) в `2b8dcc0` (2026-08-05; архивация в `8e793a9` 2026-08-03, `WITHDRAWAL_FEE_RATE=0.0` в `25aad53` 2026-11-21, очистка остаточных комментариев и `*_API_KEY` в `cb70b75`–`36de495` 2026-11-25–2026-11-26). **Причина:** стратегия работает строго внутри DMarket по стакану OBI/OFI (решение владельца). **Подробности:** `CHANGELOG.md`, записи 2026-08-05 и 2026-11-26.

## Reachability Table v18

### algo_pack

| Module | Callers | Status |
|--------|---------|--------|
| ewma | 3 | **ACTIVE** |
| hawkes | 1 | off by default (`STRICT_MICROSTRUCTURE_FILTERS`) |
| bayesian_stats | 1 | **ACTIVE** |
| hmm_regime | 1 | off by default (`STRICT_MICROSTRUCTURE_FILTERS`) |
| trend_strength | 1 | imported, no effect: `ranking.py` gets no price history |
| regime_detector | 2 | **ACTIVE** |

**Ранее (2026-12-14):** `sell_optimizer`, `info_theory`, `thompson_sampling`, `sliding_window` (ORPHANED) удалены вместе с мёртвыми функциями и путями без данных (multi-level OBI, slippage, Slippage-at-Risk, OFI-блок конвейера, smart reprice) — список и проверки в `research/dmarket-backtest-plan-2026-12-14.md` (локальный, не в git).

**Ранее:** в таблице были `vpin` (помечен ACTIVE, хотя импортёров 0), `garch`, `ou_process` (ORPHANED), `event_driven` (UNUSED) → файлы удалены в `58fc474` (2026-12-02). **Причина:** недостижимы из точек входа (ast-граф импортов, 0 импортёров). Боевой VPIN — `compute_vpin` из пакета `src/analysis/microstructure/`.

### microstructure (4 modules)

| Module | Callers | Status |
|--------|---------|--------|
| obi | 5 | **ACTIVE** |
| signals | 1 | off by default (`COMPOSITE_SCORE_ENABLED`) |
| volatility | 4 | **ACTIVE** |
| volume | 3 | **ACTIVE** |

## Trading Cycle

One cycle of `SnipingLoop.run_cycle`. The order of the checks is described only here. `[off]` — off by default in `src/config.py`. The numbers are the defaults.

```
START CYCLE (run_cycle); the pause between cycles is SCAN_INTERVAL = 30 s, longer while DMarket gives no prices
  │
  ├── 1. _stage_prepare
  │      ├── State reconciliation (every 20 cycles; does nothing in DRY_RUN)
  │      ├── Balance: effective = max(0, cash - BALANCE_RESERVE_USD $5)
  │      ├── Equity for the drawdown limits: cash + inventory at the buy price
  │      └── Dynamic max price = max($5 floor, effective × 10%), not above effective
  │
  ├── 2. _stage_scan
  │      ├── DMarket aggregated-prices for 40 TRACKED_TITLES; no prices → the cycle ends
  │      ├── Prices of the held items, for selling only
  │      ├── [off] Capital velocity gate
  │      ├── Cheapest listings fetch; listings older than 72 h are dropped
  │      ├── Secondary scans: float/phase (every 5 cycles), price-range (up to 100 titles), low-fee
  │      └── Prices of the items these scans found
  │
  ├── 3. _stage_prefetch
  │      ├── Reduced fee list refresh (customized-fees; other titles cost 10%)
  │      ├── Pump detection per title
  │      ├── Last sales of 5 titles, for VWAP, CVD and VPIN
  │      └── Dynamic margin = max(1%, MIN_SPREAD_PCT 6% + volatility adjustment) × event multiplier
  │
  ├── 4. _stage_evaluate (parallel, semaphore=10)
  │      ├── Rank candidates by spread
  │      └── For each candidate: _evaluate_candidate() — the first refusal ends it
  │           ├── Pre-validation (title, offer id, price ≥ $0.50, not bought before, not locked)
  │           ├── Bait detection (suspicious price changes)
  │           ├── Budget & balance (MAX_PRICE_USD, cash)
  │           ├── Dynamic max price of step 1
  │           ├── Risk gate (pump blacklist, daily trades and loss, 3 losses in a row, drawdown)
  │           ├── Kelly sizing (Bayesian + EWMA, Half Kelly 50%): the price must fit the position
  │           ├── Order book has a bid and an ask: one order or more on each side,
  │           │   MIN_BID_ASK_COUNT (2) in total
  │           ├── [off] Microstructure pipeline (STRICT_MICROSTRUCTURE_FILTERS):
  │           │   OBI, queue imbalance, VWAP, CVD, VPIN, adverse selection,
  │           │   vol regime, roll spread, Hawkes, Bollinger, DEMA,
  │           │   MACD, Hurst, HMM regime
  │           ├── Spend limit: 15% of the cash per day, 10% per buy
  │           ├── Crash detection (3 price falls in a row)
  │           ├── [off] Sales filter (USE_LIQUIDITY_FILTER)
  │           ├── Wash trading detection
  │           ├── Volatility validation
  │           ├── First look for an edge: spread, price below recent sales, or demand score; none → reject
  │           ├── Price above 1.5 × best ask → reject
  │           ├── Market price = best_bid - $0.01, raised by the value detection layers:
  │           │   float premium, dirty BS, filler demand,
  │           │   pattern/phase, sticker value, float-date; a luxury sticker → reject
  │           ├── Market price with the premiums below 1.02 × buy price → reject
  │           ├── Fee evaluation (sell + withdrawal; the buyer pays no fee): a profit must remain,
  │           │   and the best bid alone must return the money (except for a rare item)
  │           ├── Spread gate — the only entry condition, see below
  │           ├── Minimum profit: dynamic margin × time of day + 0.5% per day of the trade lock
  │           ├── Saturation check (max same-item holdings)
  │           ├── Lock-aware inventory cap (≤80%)
  │           └── [off] Composite microstructure score (reject if < 0.2)
  │
  ├── 5. _stage_execute
  │      ├── Balance is read again
  │      ├── Slippage protection (re-verify listing prices, abort if >5%)
  │      ├── Pre-trade risk check (in DRY_RUN after the simulated buy request)
  │      ├── Inventory caps, cash and daily spend for the whole batch (cumulative tracking)
  │      ├── Live only: a buy_intents row is written first
  │      ├── PATCH /exchange/v1/offers-buy
  │      └── Response parsing → virtual inventory recording, Telegram message
  │
  └── 6. _stage_postprocess
         ├── Auto-resale of unlocked items, never of exclusive ones
         │   ├── Stop-loss and take-profit
         │   ├── DMarket best_bid pricing (via _current_agg_prices)
         │   ├── [off] Avellaneda-Stoikov reservation price (AS_ENABLED)
         │   ├── [off] VWAP bands (VWAP_BANDS_ENABLED), DOM gap-aware pricing (DOM_GAP_ENABLED)
         │   └── POST /marketplace-api/v2/offers:batchCreate, Telegram message
         ├── Repricing unsold offers (every 60 cycles; in DRY_RUN only a log line)
         │   └── POST /marketplace-api/v2/offers:batchUpdate
         ├── Equity update for the drawdown limits
         └── Telemetry + cycle metrics
```

**Spread gate, the only entry condition** (`src/core/target_sniping/validations.py:353-384`):

```
best_bid ≥ best_ask × (1 + sell_fee + WITHDRAWAL_FEE_RATE + dynamic margin)
and the spread is at least 1.3 of the fees
sell_fee = get_sell_fee_rate(title, price)
```

**OBI demand score** (`demand_strategy.py`) does not start a buy:
- OFI here is the change of OBI between two scans: `OFI = OBI_current - OBI_previous`; OFI < -0.1 halves the score. The formulas of OBI and queue imbalance: `README.md`.
- The score is computed only when there is no spread and the price is not below recent sales; the spread gate then rejects such a candidate.
- It keeps a smoothed OBI of the title. A positive value raises the Kelly price limit at the next evaluations of the title (`buy_decision.py:239-248`, the code calls it OFI).

**Ранее:** `FairPriceCalculator` (`src/api/fair_price_calculator.py`) → удалено без замены в `25aad53` (2026-11-21). **Причина:** мёртвый код, живых ссылок от точек входа нет.

## Project Structure

```
src/
├── __main__.py                    # Entry point
├── config.py                      # Pydantic BaseSettings (~470 lines)
├── inventory_manager.py           # DMarket inventory sync
│
├── core/                          # Application infrastructure + trading engine
│   ├── target_sniping/            # MAIN TRADING LOOP (20+ mixin files)
│   │   ├── core.py                # SnipingLoop — main class, 10 mixins
│   │   ├── cycle_orchestrator.py  # 6-stage pipeline orchestration
│   │   ├── filter.py              # Candidate filtering (risk, Kelly, spread gate)
│   │   ├── buy_decision.py        # Profit checks, caps, Kelly sizing
│   │   ├── microstructure_pipeline.py  # OBI/VWAP/VPIN/Hawkes/Bollinger/DEMA/MACD/Hurst (off)
│   │   ├── validations.py         # Standalone validation checks (404 lines)
│   │   ├── ranking.py             # Spread ranking + regime + trend
│   │   ├── pricing.py             # Price calculations (float, pattern, fade)
│   │   ├── execution.py           # Buy execution + slippage check
│   │   ├── position_guard.py      # Fee-aware stop-loss/take-profit
│   │   ├── scanner.py             # Market scanner + DOM cache
│   │   ├── crossed_bids.py        # Best bid above best ask: which bid takes any copy
│   │   ├── cycle_watch.py         # When the last cycle worked, why later ones did not
│   │   ├── resale.py              # Resale mixin (DRY/PROD routing)
│   │   ├── resale_prod.py         # Production resale + A-S pricing
│   │   ├── resale_dry.py          # DRY_RUN resale simulation
│   │   ├── telemetry.py           # Health/equity telemetry
│   │   ├── sticker_cache.py       # Two-tier sticker evaluation
│   │   ├── underpriced.py         # DMarket underpriced detection
│   │   └── scheduler.py           # Cycle scheduling + error recovery
│   ├── autonomous_scanner.py      # Main bot runner with retry/backoff
│   ├── daily_briefing.py          # Daily P&L + risk report
│   ├── event_shield.py            # Event-driven trading shield
│   ├── held_money.py              # Is the sale money DMarket holds inside `usd` of the balance
│   ├── live_shadow.py             # Shadow trading engine
│   ├── shadow_engine.py           # Shadow/Paper trading engine
│   └── ...
│
├── analysis/                      # Market microstructure + quantitative algorithms
│   ├── algo_pack/                 # algorithm modules (see Reachability Table)
│   │   ├── hmm_regime.py          # HMM 4-state regime detection
│   │   ├── hawkes.py              # Hawkes process (frenzy detection)
│   │   ├── ewma.py                # EWMA + DEMA/MACD + adaptive Kelly
│   │   ├── bayesian_stats.py      # Beta win-rate distribution
│   │   ├── regime_detector.py     # Markov regime + Hurst
│   │   └── trend_strength.py      # LIS trend detection
│   ├── microstructure/            # OBI, signals, volume, volatility
│   ├── seasonal.py                # Seasonal timing multipliers
│   └── orderbook.py               # Orderbook gap analysis
│
├── analytics/                     # Self-reflection, filler demand, sticker value
│   ├── filler_tracker.py          # Trade-up filler demand
│   ├── stickers_evaluator.py      # Sticker combo premium
│   └── self_reflection.py         # Adaptive parameter tuning
│
├── api/                           # DMarket API client + parsing
│   ├── dmarket_api_client/        # DMarket Trading API v2 (mixin-based)
│   │   ├── core.py                # Ed25519 signing, rate limiting
│   │   ├── market.py              # aggregated-prices, v2/offers, targets-by-title, last-sales
│   │   ├── account.py             # GET /marketplace-api/v2/user/inventory
│   │   ├── offers.py              # batchCreate/batchUpdate/batchDelete
│   │   ├── targets.py             # PATCH /exchange/v1/offers-buy
│   │   ├── user_targets.py        # Own buy orders; not used by the trading loop
│   │   ├── buy_orders.py          # Which buy orders of a title accept any copy
│   │   ├── fees.py                # GET /exchange/v1/customized-fees
│   │   ├── rate_limiter.py        # EndpointRateLimiter
│   │   ├── backoff.py             # Circuit breaker
│   │   └── exceptions.py          # API exceptions
│   └── dmarket_parser.py          # Response parsing (Python)
│
├── risk/                          # Risk management
│   ├── risk_manager.py            # Central risk orchestrator
│   ├── price_validator.py         # Arbitrage profit validation
│   ├── pump_detector.py           # FOMO/pump detection
│   ├── liquidity_manager.py       # Liquidity-aware position sizing
│   ├── fatal_errors.py            # Error classification
│   ├── error_reporter.py          # Unified error reporting
│   ├── security_auditor.py        # Secret leak detection
│   └── ...
│
├── db/                            # SQLite persistence (4 databases, 20 tables)
│   ├── price_history/             # State + History DBs (mixin-based, 10 mixins)
│   │   ├── core.py                # Connection management, WAL, migrations
│   │   ├── history.py             # Price history queries
│   │   ├── inventory.py           # Virtual inventory CRUD
│   │   ├── buy_intents.py         # Buys written before their request (live only)
│   │   ├── analytics_logs.py      # Analytics logging
│   │   ├── targets.py             # Active targets persistence
│   │   ├── asset_status.py        # Trade protection tracking
│   │   ├── low_fee.py             # Low-fee item tracking
│   │   ├── state.py               # Scanning state persistence
│   │   └── pump_blacklist.py      # Pump blacklist
│   └── profit_tracker.py          # Trading DB (trades + daily P&L)
│
├── telegram/                      # Telegram bot interface
│   ├── notifier.py                # Async notification sender, queue kept on disk
│   ├── notify_settings.py         # Report switches and quiet hours (/notify)
│   └── control_bot/               # Full Telegram bot (24 files)
│
├── collector/                     # Snapshot collector for the backtest
└── utils/                         # Vault, health server, charts, etc.

backtest/                          # Offline backtest v2 harness (no network; main files, all of them — backtest/AGENTS.md)
├── __init__.py
├── fake_client.py                 # Strict offline DMarket client + _FeesMixin
├── decision_log_buffer.py         # decision_logs written once per tick (result-preserving)
├── hmm_native.py, hmm_rs/hmm.rs   # HMM calibration in Rust, M1-ALL only (result-preserving)
├── snapshots.py                   # snap_*/ticks_* csv.gz loader, episodes, git dataset id
├── engine.py                      # Tick loop, exits before run_cycle, equity/DD tracking
├── history_index.py               # O6: in-memory price_history index (result-preserving)
├── run_one.py                     # Isolated single-run CLI (python -I -B)
├── metrics.py                     # P&L grid, cluster bootstrap, mode deltas, Markdown
├── run_matrix.py                  # 4x2 matrix runner with pre-flight gates; --cell / --aggregate-from
├── requirements-bt.lock           # P4: exact dependency versions for backtest runs (Deck freeze)
├── synth_repo.py                  # P4b: synthetic snapshot data repo (tests + GitHub synth run)
├── keys/bt-results-2CC1E58E.pub.asc # P4b: owner's GnuPG public key for encrypting cell results
└── bench.py                       # Manual synthetic benchmark (300 titles x 120 ticks)
```

## Data Flow Pipeline & Module Boundaries

```mermaid
flowchart TD
    API[DMarket API] -->|Raw JSON| Parser[dmarket_parser.py (Python)]
    Parser -->|Parsed Data| AggDict[aggregated_prices dict]
    AggDict -->|Prices| Filter[filter.py]
    
    subgraph Target Sniping Core
        Filter -->|no spread: demand score only| Strategy[demand_strategy.py]
        Filter -->|price, equity| Risk[risk_manager.py]
        Risk -.->|pre/post trade checks| Exec
        Filter -->|Approved Offers| Exec[execution.py]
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
| **filter.py** | Pre-trade filtering | Reads `best_bid`/`best_ask`, filters via risk gate, Kelly, `has_intra_spread` and profit checks; returns the buy |
| **demand_strategy.py** | OBI/OFI demand score | Reads prices and counts, returns a score; does not start or stop a buy |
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

## API Endpoints (Verified)

All 30 operations of the spec with units and limits: [DMARKET_API_FULL_SPEC.md](DMARKET_API_FULL_SPEC.md).

| Operation | Method | Endpoint | File, method |
|-----------|--------|----------|------|
| **Balance** | GET | `/account/v1/balance` | `account.py`, `get_real_balance` |
| **User inventory** | GET | `/marketplace-api/v2/user/inventory` | `account.py`, `get_user_inventory` |
| **Market scan** | GET | `/marketplace-api/v2/offers` | `market.py`, `get_market_items_v2` |
| **Aggregated prices** | POST | `/marketplace-api/v1/aggregated-prices` | `market.py`, `get_aggregated_prices` |
| **Buy orders of a title** | GET | `/marketplace-api/v1/targets-by-title/{game_id}/{title}` | `market.py`, `get_ordinary_bid`; `buy_orders.py` |
| **Last sales** | GET | `/trade-aggregator/v1/last-sales` | `market.py`, `get_last_sales` |
| **Customized fees** | GET | `/exchange/v1/customized-fees` | `fees.py`, `get_customized_fees_all` |
| **Buy (instant)** | PATCH | `/exchange/v1/offers-buy` | `targets.py`, `buy_items` |
| **Sell (batch)** | POST | `/marketplace-api/v2/offers:batchCreate` | `offers.py`, `batch_create_offers_v2` |
| **Reprice (batch)** | POST | `/marketplace-api/v2/offers:batchUpdate` | `offers.py`, `batch_edit_offers_v2` |
| **Cancel (batch)** | POST | `/marketplace-api/v2/offers:batchDelete` | `offers.py`, `batch_delete_offers_v2` |
| **User offers** | GET | `/marketplace-api/v2/user/offers` | `offers.py`, `get_user_offers` |
| **Closed offers** | GET | `/marketplace-api/v1/user-offers/closed` | `offers.py`, `get_user_closed_offers` |
| **Own targets** (not used by the trading loop) | GET, POST | `/marketplace-api/v2/user/targets`, `/marketplace-api/v1/user-targets/closed`, `/create`, `/delete` | `user_targets.py` |

## External Oracles History

**Ранее:** внешние оракулы (`multi_source_oracle.py`, `csfloat_oracle.py`, `steam_oracle.py`, `waxpeer_oracle.py`) → перенесены в `8e793a9` (2026-08-03), удалены и заменены в торговом контуре (`filter.py`, `resale_prod.py`, `resale_pipeline.py`) на DMarket-only логику (`agg_prices`) в `2b8dcc0` (2026-08-05), с последующей очисткой `ORACLE_*`/остатков в `090fc78` (2026-08-05) и `cb70b75`–`36de495` (2026-11-25–2026-11-26). **Причина:** отказ от внешних оракулов, стратегия ограничена DMarket (решение владельца). **Подробности:** `CHANGELOG.md`, записи 2026-08-05 и 2026-11-26.

## Risk Management

| Instrument | Description |
|------------|-------------|
| Half Kelly (50%) | `f* = win_rate - (1 - win_rate) / win_loss_ratio` |
| Confidence-Weighted Kelly | Kelly with Bayesian win rate, EWMA volatility and a positive smoothed OBI of the title |
| Fee-Aware Stop-Loss | Fires when the lowest ask is 5% below the buy price (`STOP_LOSS_PCT` 10 minus 5 points kept for the fee); the offer never loses more than 15% after the real fee |
| Fee-Aware Take-Profit | Sells when the best bid is above the buy price by `TAKE_PROFIT_PCT` (15%) after the sell fee |
| Drawdown Freeze | Stop buys at 15% drawdown from peak, sells go on; the soft halt stops buys from 5%, in DRY_RUN from 1.5% |
| Pump Detector | 15% spike/1h → 24h blacklist |
| Lock-Aware Cap | No buy if locked value + price is above 80% of the effective balance |
| Capital Velocity | OFF by default (`CAPITAL_VELOCITY_ENABLED`); min 0.5× turnover/week |
| HMM CRISIS Gate | OFF by default (`STRICT_MICROSTRUCTURE_FILTERS`); hard block of all buys at CRISIS regime |
| State Reconciliation | Virtual vs real inventory sync, live only |
| Portfolio Concentration | Item limit only (`MAX_SAME_ITEM_HOLDINGS` = 3) |

## Execution Safety

| Control | File | Description |
|---------|------|-------------|
| Slippage Protection | `execution_prepare.py` | Re-verify listing prices before buy; abort if >5% increase |
| Idempotency Keys | — | Not sent: spec v2.0.0 has no idempotency key (`tests/unit/test_no_client_order_id.py`). **Ранее:** `clientOrderId` = SHA256(item_id + price_cents)[:16] → removed in `672927e` (2026-11-21). |
| Buy Intent | `execution.py` | With real money a row in `buy_intents` is written before the buy request; without it nothing is bought. A row left open by a stopped process is settled at the start and before the next buy |
| Inventory Cap | `execution_prepare.py` | Cumulative tracking prevents intra-batch overspending |
| Circuit Breaker | `backoff.py` | Blocks requests when circuit is open (5 consecutive failures) |
| Stop-Loss, Take-Profit | `position_guard.py` | Only after the 7-day lock; conditions in Risk Management |

## Execution Strategy

**Current (v12.3+):** Bot operates exclusively via **instant-buy** (`PATCH /exchange/v1/offers-buy`). This is the only active purchase path in the trading loop.

**Archived:** Target-based buying (limit orders via `batch_create_targets`/`batch_delete_targets`) was implemented in the DMarket API client but never integrated into the main trading loop. Related code (`limit_orders.py`, `check_stale_targets()`, legacy `DMarketAPI` client) archived to `trash/dead_code_2026_07_22/` for potential future use.

Since 2026-12-24 `src/api/dmarket_api_client/user_targets.py` can list, create and delete own targets as spec v2.0.0 describes them. No trading code calls it: buying with own targets waits for the backtest and the owner's decision. **Ранее:** older target methods in `targets.py` → removed in `58fc474` (2026-12-02), 0 callers and a path that is not in the spec.

---

## Backtest v2 (offline)

Офлайн-харнесс для прогона реальной логики бота по замороженным снимкам `snap_*` / `ticks_*` (`csv.gz`) без сетевых запросов (`6f4f6c47`, 2026-12-06). На старых снимках (2026-10-08 — 2026-11-19) прогоны были, например bt-v2 и bt-v3; полный список — в `backtest/past_attempts.py`. На `data-v2` стратегия не запускалась: это будет после 2027-02-17 00:00 UTC и утверждения критериев владельцем, один прогон.

### Модули (`backtest/`)

| Module | Role |
|--------|------|
| `backtest/__init__.py` | Инициализация пакета |
| `backtest/fake_client.py` | Строгий офлайн-клиент `FakeDMarketClient(_FeesMixin)` и `TickQuote`; реальный `_FeesMixin`; `make_request` (`RuntimeError`) и неизвестные атрибуты (`AttributeError`) фиксируются и отклоняются |
| `backtest/snapshots.py` | Загрузчик `snap_*`/`ticks_*` (`DEFAULT_MIN_RUN_ID = 37779348705`), исключение не-`ok` тиков, эпизоды офферов `"<title>#<n>"` с `createdAt` в начале эпизода, идентификация датасета по git tree hash (`identify_git_dataset`) |
| `backtest/engine.py` | Тиковый цикл (`clock.set_now`), выходы разблокированных позиций до `run_cycle`, заглушки для sandbox randomness / postprocess / Telegram (`StubNotifier`), учёт cash и mark-to-market equity/drawdown, счётчики capital-velocity skips, soft-halt rejections и drawdown-freeze cycles, fast sleep с защитой от зацикливания |
| `backtest/history_index.py` | O6: копия `price_history` в памяти процесса бэктеста; `get_recent_prices` с семантикой SQL (`recorded_at > cutoff`, `ORDER BY recorded_at DESC`, равные метки — в порядке вставки), запись по-прежнему в SQLite |
| `backtest/run_one.py` | Изолированный запуск одного прогона (`python -I -B`) |
| `backtest/metrics.py` | Сетка P&L (`FEE_GRID = (0.02, 0.05, 0.07, 0.10)` × `bid`/`ask`), закрытые и открытые позиции отдельно, линейные перцентили (`method="linear"`), cluster bootstrap по `title` (`BOOTSTRAP_B = 10000`, `BOOTSTRAP_SEED = 20261205`), дельты режимов, детерминированный Markdown |
| `backtest/run_matrix.py` | Оркестратор матрицы `4 × 2` (`MODES = ("M0", "M1", "M1-E3", "M1-S0")` × `BALANCES = (43.0, 1000.0)`), каждый прогон в отдельном подпроцессе; режимы `--cell` и `--aggregate-from` (P4). Константы — `backtest/matrix_config.py`, ворота — `backtest/matrix_gates.py`, отчёт — `backtest/matrix_report.py` |
| `backtest/collected_data.py` | Собранные продажи и комиссии (`sales_*`, `fees_*`, `run_*`), видимые с конца запуска сборщика (`visibility="end"`) или с его начала (`"start"`, чувствительность) |
| `backtest/signal_metrics.py` | M1 (доходность минус рынок остальных названий) и M2 (чистая доходность), единица — название, поправка Бенджамини–Хохберга, вывод `yes` / `no` / `not enough data`; без `--rho` (интервал M1) и `--rho-raw` (интервал M2) вывода нет |
| `backtest/past_attempts.py` | Прошлые прогоны на реальных данных с источником и статусом; выводятся в отчёте матрицы и `signal_metrics` |
| `backtest/price_dispersion.py` | σ и две ρ только по ценам, до первого прогона: `rho` без общего движения рынка (для M1), `rho_raw` с ним (для M2); на собранных данных требует утверждённые критерии и их sha256 |
| `backtest/maker_scheme.py`, `backtest/maker_run.py` | Вариант C: покупка заявкой, продажа с витрины (исследование) |
| `backtest/requirements-bt.lock` | Точные версии зависимостей для прогонов бэктеста (P4): 113 пакетов из `requirements.txt` и `requirements-dev.txt`; ограничения для `-r requirements.txt -r requirements-dev.txt -c backtest/requirements-bt.lock` |
| `backtest/synth_repo.py` | Синтетический репозиторий снимков (2 названия, 6 тиков прогрева, перевёрнутый тик покупки, выход через 168 ч): `python -B -m backtest.synth_repo OUT_DIR` → `OUT_DIR/syn_repo`, `synth.json` (`data_commit`, `tree_hash`, `files_count`), `titles.json`; используется тестами `test_run_matrix.py` и синтетическим прогоном на GitHub. Не реальные данные |
| `backtest/keys/bt-results-2CC1E58E.pub.asc` | Открытый ключ GnuPG владельца (отпечаток `2CC1E58EC479DFC26C4055AC72DC5F1B8692F15F`, подключ шифрования cv25519 `DF5A07A444726162FA8864AE69F6D8AEA8F5BACD`, до 2028-12-07) для шифрования результатов ячеек на GitHub; закрытый ключ только на Deck |
| `backtest/bench.py` | Ручной синтетический бенчмарк (300 titles × 120 ticks: 60 warmup + 60 trading), запускающий `backtest/run_one.py` в изолированных подпроцессах |

### Изоляция процесса (`backtest/run_one.py`)

- **Явное окружение:** `build_isolated_env` (`backtest/run_one.py:80-104`) формирует минимальный словарь окружения (`PATH`, `HOME`, `TZ="Europe/Bucharest"`, `PYTHONHASHSEED="0"`, `DMARKET_DATA_DIR`, `DRY_RUN="true"`, `TRADE_LOCK_HOURS="168"`, `PRICE_HISTORY_RECORDING_ENABLED`, `SEASONAL_TIMING_ENABLED`) без наследования секретов.
- **Блокировка `dotenv`:** `_install_dotenv_guards` (`backtest/run_one.py:34-37`) подменяет `dotenv.load_dotenv` и `dotenv.dotenv_values` до импорта `src.*`.
- **Временный каталог данных:** `_prepare_isolated_workdir` (`backtest/run_one.py:107-130`) переводит `cwd` и `DMARKET_DATA_DIR` во временный каталог (репозиторный `data/` не затрагивается).
- **Пост-импортная проверка:** `_verify_post_import_isolation` (`backtest/run_one.py:133-155`) проверяет отсутствие имён из `SECRET_ENV_NAMES`, `Config.DMARKET_SECRET_KEY is None`, `Config.DRY_RUN is True` и подмену `src.utils.vault.load_dotenv`.

### Ускорение: пакетная запись `decision_logs`

- `BacktestConfig.batch_decision_log` (по умолчанию `False`); `backtest/run_one.py` всегда передаёт `True`. `DecisionLogBuffer` (`backtest/decision_log_buffer.py`) на время прогона подменяет `price_db.log_decision`: строки копятся в памяти и пишутся одним commit в конце тика, остаток — при снятии подмены, в том числе после исключения. Бот пишет по-прежнему: один commit на строку. Тесты: `tests/backtest/test_decision_log_buffer.py`.

### Ускорение: БД без потоков

- `BacktestConfig.inline_db` (по умолчанию `False`); `backtest/run_one.py` всегда передаёт `True`. На время прогона `price_db.run_in_thread` выполняет запрос сразу, под тем же `_db_lock`, без пула потоков; после прогона, в том числе после исключения, подмена снимается. Бот работает через пул по-прежнему. Тесты: `tests/backtest/test_inline_db.py`.

### Ускорение: HMM на Rust

- `BacktestConfig.native_hmm` (по умолчанию `False`); `backtest/run_one.py` передаёт `True` только для `M1-ALL` и `M1-ALLC`. `backtest/hmm_native.py` на время прогона заменяет `HMMRegimeDetector.calibrate` версией из `backtest/hmm_rs/hmm.rs` (один файл без зависимостей, команда сборки — в docstring `hmm_native.py`). Библиотеки нет — работает Python, в логе предупреждение. Перед установкой обе версии сверяются побитово, при расхождении прогон останавливается. При правке `hmm_regime.py` менять и `hmm.rs`. Бот и `src/` Rust не используют. Тесты: `tests/backtest/test_hmm_native.py` (без `rustc` пропускаются).

### Ускорение: индекс истории цен (O6)

- `BacktestConfig.history_index` (по умолчанию `False`); `backtest/run_one.py` всегда передаёт `history_index=True`. На время прогона `HistoryIndex` (`backtest/history_index.py`) подменяет у экземпляра `price_db` три метода: `record_prices_batch` (запись в SQLite + в копию), `get_recent_prices` (из копии под `_db_lock`), `cleanup_old_prices` (удаление в SQLite + в копии); после прогона подмена снимается. Остальные чтения `price_history` идут в SQLite; `src/` не изменён. В результат пишутся `history_index` и `history_index_ties` (число равных меток времени у одного названия; ожидается 0).
- **Ранее:** в режимах M1 каждый тик `PumpDetector.check_price` (`src/risk/pump_detector.py:219`) читал `get_recent_prices(title, days=2)` из SQLite для всех 300 названий (`cycle_orchestrator.py:420-424`); профиль P1 (py-spy, 2026-12-07): ≈ 61% времени, ≈ 2.8 с на торговый тик, прогноз прогона M1 ≈ 6.3 ч → заменено 2026-12-08 (запись `CHANGELOG.md` «Backtest: in-memory price_history index (O6)»). **Причина:** лимит 6 ч на job GitHub Actions и оговорка O6 (ускорения только в `backtest/`, только сохраняющие результат). Тесты: `tests/backtest/test_history_index.py` (совпадение с SQL на случайных последовательностях, в т.ч. с равными метками; JSON прогона M1 с индексом и без — одинаков).

### Профиль конфигурации «как на Deck» (O5 v2)

- `backtest/run_one.py` всегда передаёт `BacktestConfig(config_overrides=DECK_PROFILE_2026_12_06)` (`DECK_PROFILE_NAME = "DECK_2026_12_06"`, `backtest/engine.py`): `MIN_SPREAD_PCT=1.5`, `MAX_SAME_ITEM_HOLDINGS=2`, `PRICE_RANGE_SCAN_ENABLED=False` — поля `.env` Deck, влияющие на путь покупки. Значения зафиксированы в коде, `.env` при прогоне не читается. В результат пишутся `config_profile`, `config_overrides`, `applied_config`.
- Допустимые ключи — только `ALLOWED_CONFIG_OVERRIDES` (ключ и тип проверяются до любых изменений, иначе `ValueError`). `_config_targets` дополнительно берёт объекты `Config` модулей `core`, `demand_strategy`, `resale_pricing`, `strategies.base` из `sys.modules`; оба новых поля входят в снимок и восстановление настроек.
- Сознательные расхождения с Deck: 300 названий (D10); `TRADE_LOCK_HOURS=168` (D6) с 2026-12-17 совпадает с `src/config.py`. Самоанализ (`scheduler.py:236-237`) вне `run_cycle` не моделируется — `MIN_SPREAD_PCT` весь прогон 1.5.
- **Ранее:** бэктест шёл с `Config` по умолчанию (`MIN_SPREAD_PCT=6.0`, `MAX_SAME_ITEM_HOLDINGS=3`, `PRICE_RANGE_SCAN_ENABLED=True`) → заменено 2026-12-06 (запись `CHANGELOG.md` «Backtest: Deck configuration profile (O5 v2)»). **Причина:** решение владельца бэктестить конфигурацию бота на Deck; из 10 расхождений `.env` Deck на путь покупки влияют три поля (оговорка O5 v2). Тесты: `tests/backtest/test_config_profile.py`.

### Ворота `run_matrix` (`backtest/matrix_gates.py:38-90`)

Перед чтением содержимого снимков `_run_preflight_gates` проверяет:
1. Флаг однократного запуска `--i-understand-single-run` (`matrix_gates.py:53-54`).
2. Новый `--out-dir` (каталог не должен существовать, `matrix_gates.py:56-57`).
3. Чистое рабочее дерево (`git status --porcelain` пуст, `matrix_gates.py:62-68`).
4. `HEAD == tag bt-v4` (`REQUIRED_TAG = "bt-v4"`, `matrix_config.py:13`, `matrix_gates.py:70-77`); для `--cell` тег задаёт `--required-tag` (`bt-v4`, `bt-v4-probe`, `bt-s2-before`, `bt-s2-after`, `bt-sig-a`, `bt-sig-ab`; `CELL_TAGS`, `run_matrix.py:63`).
5. Хэш дерева снимков (`tree_hash == --expect-tree-hash`, `matrix_gates.py:79-83`).
6. Число файлов снимков (`len(paths) == --expect-files`, `matrix_gates.py:85-88`).

- **Ранее:** `REQUIRED_TAG = "bt-v1"` → стало `"bt-v2"` 2026-12-08 (запись `CHANGELOG.md` «Backtest: matrix cells and aggregation for GitHub Actions (P4)»). **Причина:** официальный прогон матрицы идёт на коде с O5 v2 + O6 + P4 (тег `bt-v1` = `e5499f3f`, до O6); план `research/dmarket-bt-github-speedup-plan-2026-12-07.md` (файл не сохранился).
- **Ранее:** `REQUIRED_TAG = "bt-v2"`, `EXPECTED_DATASET_SHA256 = 2207734d…fccd` → стало `"bt-v3"` и `4f6bebcc…26cd` 2026-12-11. **Причина:** в движке бэктеста изменена формула денег (списываются все купленные строки, не только `idle`) и оценка капитала по тикам (учитываются `listed`/`selling`), поэтому результаты `bt-v2` с новыми несравнимы; прежний ожидаемый sha256 не совпадал ни с `sha256_manifest`, ни с `sha256_concat` (отчёт bt-v2: `Matches expected sha256 … False`), новое значение — `sha256_manifest` из манифестов всех ячеек bt-v2.
- **Ранее:** `REQUIRED_TAG = "bt-v3"` → стало `"bt-v4"` 2026-12-11 (O3b). В `bt-v3` бэктест покупал на перевёрнутых тиках (O3: ask < bid), поэтому результаты `bt-v3` с `bt-v4` несравнимы.
- O3b (2026-12-11): `BUY_INVERTED = False` в `run_matrix.py` — на тиках ask < bid фейковый клиент не выставляет оффер (в данных до сборщика 1.3 такой ask — P2P-цена); `run_one --no-buy-inverted`; ключ `buy_inverted` в манифесте (входит в `MANIFEST_IDENTITY_KEYS`). Выходы и оценка капитала перевёрнутые тики и раньше игнорировали (`is_valid_quote`).
- Ограничение датасета `ed8c5f6d` (2026-12-13): `get_aggregated_prices` фейкового клиента отдаёт ask снимка как есть, а в снимках сборщика до 1.3 он включает P2P. Бот шлёт `includeP2p: false` (спецификация `docs.dmarket.com/v1/swagger.html`, сверено 2026-12-13: «filter.includeP2p: Optional, defaults to true. offerBestPrice and offerCount include active P2P listings … Send false for DMarket offers only.»). Живой ответ `logs/api/20261211-132022_aggregated-prices.json` на 5 предметах: ask DMarket выше ask с P2P на всех пяти (с P2P → без P2P, центы: 86→120, 52→89, 80→282, 71→298, 50→143); на трёх перевёрнутых с P2P предметах офферы DMarket есть и стоят выше бида (282/7 шт. при биде 182, 298/1454 при 238, 143/304 при 91). Восстановить ask DMarket из снимков нельзя (признака P2P в них нет), поэтому ask в бэктесте на `ed8c5f6d` занижен; на перевёрнутых тиках покупку P2P-листинга исключает только O3b. Данные без P2P — только у сборщика 1.3 (`INCLUDE_P2P = False`, `src/collector/obi_collector.py:39`).

### Ячейки и сборка отчёта (P4)

- `--cell NAME` (`execute_cell`, `run_matrix.py:282`): те же ворота, один прогон ячейки из `CELLS` (`M0_43` … `M1-S0_1000`, `matrix_config.py:14`) → `runs/NAME.json` и `runs/NAME.manifest.json` (sha256 JSON, `data_commit`, `tree_hash`, `files_count`, sha256 датасета, `code_head`, `code_tag`, `buy_inverted`, `synthetic_test`, версия/сборка Python, платформа, версия SQLite, `elapsed_s`). `buy_inverted` в манифест пишется из JSON прогона; если он не равен `BUY_INVERTED`, ячейка останавливается до записи манифеста (2026-12-13, находка аудита: флаг `--no-buy-inverted` мог не дойти до `run_one`).
- `--aggregate-from DIR` (`aggregate_cells`, `run_matrix.py:379`): те же ворота; ищет `*.manifest.json` в любой вложенности; требует ровно 8 ячеек без дублей, sha256 каждого JSON = манифест, поля `MANIFEST_IDENTITY_KEYS` (`run_matrix.py:72`) одинаковы во всех ячейках и совпадают с аргументами и локальным `HEAD`, `buy_inverted` в JSON каждой ячейки равен манифесту; пишет `report.json`, `report.md`, `cells_manifest.json`.
- Отчёт собирает одна функция `_build_matrix_report` (`matrix_report.py:95`) для обоих путей; `python_version` в сводном отчёте берётся из манифестов. Тест: сводный отчёт из 8 ячеек байт-в-байт равен отчёту последовательной матрицы.
- `--cell` и `--aggregate-from` взаимоисключающие; без них — прежний последовательный прогон всех 8 ячеек.
- `--required-tag` (P4b, только с `--cell`): `bt-v4` (по умолчанию), `bt-v4-probe` — пробный прогон на GitHub (реальные `M0_43`, `M1_43` до официального), `bt-s2-*` — этап 2 аудита алгоритмов, `bt-sig-*` — проверка сигнала на `data-v2`. Ворота проверяют `HEAD == <тег>^{commit}`, в манифест пишется `code_tag=<тег>`; сборка принимает только `bt-v4`, поэтому ячейки пробы в официальный отчёт не попадут.
- **Ранее:** `--cell` требовал только тег `bt-v2` → стало: `--required-tag` 2026-12-08 (запись `CHANGELOG.md` «Backtest: probe tag and synthetic data module for GitHub runs (P4b)»). **Причина:** push тега `bt-v2` запускает официальный прогон, поэтому проба на реальных данных под тегом `bt-v2` невозможна; решение владельца 2026-12-08 («Флаг тега в коде»).

### Прогон матрицы на GitHub Actions (P5)

- Workflow `.github/workflows/backtest-matrix.yml` (2026-12-08, фраза владельца «разрешаю: правка .github/workflows»). Запуск только push тега: `bt-v4-synth` — 8 ячеек на синтетике (`backtest/synth_repo.py`, job `synth-repo` строит один репозиторий данных и передаёт его артефактом), `bt-v4-probe` — реальные `M0_43` и `M1_43` с `--required-tag bt-v4-probe`, `bt-v4` — официальные 8 ячеек (до 2026-12-11 — `bt-v2*`, затем `bt-v3*`), `bt-s2-before` и `bt-s2-after` — `M1_1000` и `M1-ALL_1000`. Без `workflow_dispatch` и расписания; `permissions: contents: read`; секретов нет.
- Ячейка: checkout тега (actions на полных SHA, `persist-credentials: false`) → тег = HEAD, чистое дерево → для реальных данных `git fetch --depth=1` коммита `ed8c5f6d…`, tree `2bd628d7…`, 510 файлов → Python 3.14.8 → venv в `$RUNNER_TEMP` с `-c backtest/requirements-bt.lock` и сверкой `pip freeze` с lock → `run_matrix --cell` (вывод только в лог-файл) → в сводку job только манифест (ячейка, тег, коммит, sha256 JSON, версии, время) → JSON и лог шифруются открытым ключом `backtest/keys/bt-results-2CC1E58E.pub.asc` → артефакт `<вид>-<ячейка>`: `.gpg` + манифест, хранение 7 дней.
- Сборка отчёта — на Deck: `gh run download`, расшифровка `<ячейка>.json.gpg` → `<ячейка>.json` рядом с манифестом, `run_matrix --aggregate-from` (для синтетики — `--synthetic-test --repo-root <synth>/syn_repo` из артефакта `synth-repo`).
- Правило «единственный прогон»: официальный — первый прогон по тегу `bt-v4`; Re-run только при сбое инфраструктуры и до просмотра результатов.

### Синтетический режим

Флаг `--synthetic-test` в `backtest/run_matrix.py` отключает проверки чистого дерева и тега `bt-v4` (`matrix_gates.py:62`), помечает Markdown-отчёт заголовком `SYNTHETIC — НЕ РЕЗУЛЬТАТ` (`matrix_report.py:48`) и запрещён при `--data-commit`, равном `FROZEN_REAL_DATA_COMMIT` (`ed8c5f6d512bb9e59d7dba2b1857efcb286ed994`, `matrix_config.py:11`, `matrix_gates.py:50-51`).

### Тесты

- `tests/backtest/` — 24 файла, 196 тестов (2027-01-01); список — `ls tests/backtest/`.

---

## Key Files

| File | Purpose |
|------|---------|
| `src/core/target_sniping/core.py` | Main SnipingLoop (10 mixins) |
| `src/core/target_sniping/cycle_orchestrator.py` | 6-stage pipeline |
| `src/core/target_sniping/filter.py` | Candidate evaluation: risk, Kelly, spread gate |
| `src/core/target_sniping/execution.py` | Buy execution + slippage check |
| `src/core/target_sniping/position_guard.py` | Fee-aware stop-loss/take-profit |
| `src/api/dmarket_api_client/targets.py` | PATCH /exchange/v1/offers-buy |
| `src/api/dmarket_api_client/user_targets.py` | Own buy orders: list, history, create, delete; not used by the trading loop |
| `src/api/dmarket_api_client/buy_orders.py` | Which buy orders of a title accept any copy |
| `src/api/dmarket_api_client/offers.py` | Sell/reprice/cancel batch endpoints |
| `src/db/price_history/core.py` | SQLite connection, WAL, migrations |
| `src/risk/risk_manager.py` | Central risk orchestrator |
| `src/config.py` | All parameters (Pydantic BaseSettings) |

---

🦅 *DMarket Quantitative Engine | v16.2 Architecture | 2027-01-01*
