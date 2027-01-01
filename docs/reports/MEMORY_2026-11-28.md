> **Отчёт на 2026-11-28, не текущее состояние.** Текущее — `docs/ARCHITECTURE.md` и `CHANGELOG.md`.

# MEMORY — DMarket Quantitative Engine (v14.9)

Актуально на 2026-11-28 (HEAD `3a1174d`). Изменения — `CHANGELOG.md`.

## 🧠 Strategic Core
The project has evolved from a heuristic-based AI bot to a **Value Detection Scanner + Spread Sniper** with **Balance-Aware Capital Management** (v14.9).

### Key Milestones
- **August–November 2026 (`2b8dcc0`, `25aad53`, `cb70b75`–`36de495`)**: **Ранее:** внешние оракулы (`multi_source_oracle.py`, `csfloat_oracle.py`, `steam_oracle.py`, `waxpeer_oracle.py`) → заменено на DMarket-only логику (`agg_prices` в `filter.py`, `resale_prod.py`, `resale_pipeline.py`) в `2b8dcc0` (2026-08-05); `WITHDRAWAL_FEE_RATE=0.0` (`src/config.py:44`) установлен в `25aad53` (2026-11-21); остаточные мёртвые ссылки, комментарии и `*_API_KEY` в `Config`/`.env.example` очищены в `cb70b75`–`36de495` (2026-11-25–2026-11-26). **Подробности:** `CHANGELOG.md`, записи 2026-08-05 и 2026-11-26.
- **November 2026 (`7f2bc37`)**: **Ранее:** Rust-крейт (`Cargo.toml`, `lib.rs`) → удалено без замены в `7f2bc37` (2026-11-28); подпись работает на PyNaCl (`src/api/dmarket_api_client/core.py:244`), парсинг — на Python (`src/api/dmarket_parser.py:40`). **Причина:** `rs1` (несовместимость с Python 3.14, медленнее PyNaCl, расхождения парсера, падение Docker). **Подробности:** `CHANGELOG.md`, запись 2026-11-28.
- **June 2026 (v14.9, историческая запись)**: Value Detection Scanner refactor (позже заменён стратегией строго внутри DMarket).
  - Relaxed HFT microstructure filters (disabled by default)
  - Vault security fix (Fernet key generation)
  - README + docs updated
- **June 2026 (v14.4)**: Balance-aware trading (8 features). Kelly sizing, drawdown freeze, dynamic max price, lock-aware cap, capital velocity. Full architecture restructuring (9+ files split). Docker multi-stage deployment. 289 tests.
- **June 2026 (v13.0)**: Capital velocity unlocked. Trade lock model fixed.
- **April 2026**: Reached v7.0. AI Debt purged.
- **Rules**: Profit > 5%, No Dota2/TF2, Strict Stop-Loss, Balance Gate, Half Kelly.

### v14.9 Value Detection Scanner (исторический раздел)

**Primary Signal — VALUE:**
**Ранее:** `value_pipelines.py` и `multi_source_oracle.py` → удалено без замены (`value_pipelines.py` архивирован в `src/_archived/` в `1055ff9` 2026-08-02 как дубликат `filter.py`, `multi_source_oracle.py` удалён в `2b8dcc0` 2026-08-05). **Причина:** отказ от дублирующего пайплайна и внешних оракулов (решение владельца). **Подробности:** `CHANGELOG.md`, запись 2026-08-05.

**Secondary Signal — SPREAD:**
```
best_bid > best_ask × (1 + FEE_RATE + WITHDRAWAL_FEE_RATE + MIN_MARGIN)
```

**Key Changes:**
- `STRICT_MICROSTRUCTURE_FILTERS=false` (HFT filters off)
- `OBI_ENABLED=false`, `OFI_ENABLED=false`, `VWAP_FILTER_ENABLED=false` (etc.)
- `MIN_TOTAL_SALES=3` (was 5)
- `BALANCE_RESERVE_USD=5.00` (was $10)
- `FEE_RATE=0.05` (`src/config.py:42`)

### Technical Stack
- **Languages**: Python 3.14.8 (Asyncio, aiohttp, NumPy; Docker: `python:3.13-slim`).
- **Storage**: SQLite (WAL mode, dual DB — OLTP state + OLAP history).
- **Deployment**: Docker multi-stage (x86_64 + ARM64), docker-compose with volumes.
- **Security**: Fernet vault (fixed in v14.9), PyNaCl Ed25519 signing, log redaction.

### v14.4 Balance-Aware Trading (8 Features)

#### 1. Dynamic Max Item Price (v14.4)
```
max_price = max(MAX_SNIPING_PRICE_FLOOR, effective_balance × BALANCE_FRACTION)
effective_balance = max(0, total_balance - BALANCE_RESERVE_USD)
```
At $43 → $5 floor. At $500 → $50. At $2000 → $200.

#### 2. Reserve Buffer ($5) (reduced in v14.9 from $10)
Unspendable safety margin. `BALANCE_RESERVE_USD=5.00`.

#### 3. Fractional Kelly (Half Kelly)
```
f* = win_rate - (1 - win_rate) geopolitical / win_loss_ratio
position = capital × KELLY_FRACTION × f*   (KELLY_FRACTION=0.50)
```

#### 4. Lock-Aware Inventory Cap
Dynamic ceiling: max items = (balance × liquid_fraction) / max_item_price.
`LOCK_AWARE_LIQUID_FRACTION=0.80`.

#### 5. Capital Velocity Constraint
Minimum 0.5× weekly sell-through rate. Pauses buying if locked items exceed velocity.

#### 6. Drawdown Freeze
If balance drops below peak × (1 - threshold), stop buying. `DRAWDOWN_FREEZE_THRESHOLD=0.15`.

#### 7. Balance-Tiered Pre-Filter
`dynamic_max_price` in ranker skips items out of budget before full evaluation.

#### 8. Sandbox Affordable/Missed Report
v14.4 sandbox simulation reports what was affordable vs what was missed due to balance constraints.

### Architecture Restructuring (June 2026 → v14.9)
- **Ранее:** `multi_source_oracle` → перенесено в `src/_archived/oracles/` в `8e793a9` (2026-08-03) и удалено без замены в `2b8dcc0` (2026-08-05). **Причина:** отказ от внешних оракулов (решение владельца).
- **microstructure** (779 lines → 4 files, max 319 each): obi, volume, volatility, signals
- **target_sniping core** (994 → 562 + scanner + scheduler + telemetry)
- **resale** (737 → 260 + 443 + 91): base, dry, prod
- **filter** extract (700 → 519 + ranking + validations)
- **Ранее:** `value_pipelines.py` → удалено из рабочего контура (перемещено в `src/_archived/value_pipelines.py`) без замены в `1055ff9` (2026-08-02). **Причина:** мёртвый код (дубликат `filter.py`, ноль вызовов из торгового пути).
- **Legacy v10 shims:** `src/analytics/backtester.py` и `src/analytics/price_analytics.py` остаются как реэкспорт-совместимость для пакетов, выделенных в `652a018` (2026-06-17); **Ранее:** `src/core/target_sniping.py` → удалено без замены в `db23378` (2026-07-14). **Причина:** мёртвый код (пакет `src/core/target_sniping/` выделен в `652a018`).

### Docker Production (June 2026)
- Multi-stage Dockerfile: Builder → Runtime (~250 MB)
- Supports x86_64 + aarch64/ARM64 (Raspberry Pi 4/5, mini-PCs, Intel Celeron)
- `tini` init, non-root user, health check at `/healthz`
- docker-compose: persistent volumes for data/ and logs/
- Memory limits: 512 MB (main bot), 256 MB (Telegram)

### Telegram Control Bot (June 2026 Fixes)
- 16 admin buttons (8 rows) — STATUS, INVENTORY, BALANCE, SELL-TOP, ANALYZE, TEST, PRICES, CLOCK, REFRESH, PANIC, STOP, START, HELP, LOGOUT, DONATE, CANCEL
- Fixed: `ADMIN_ID` → `ADMIN_IDS`, MarkdownV2 escaping
- **Ранее:** `multi_source_oracle` в `commands/test.py`, `views.py` → удалено без замены в `2b8dcc0` (2026-08-05; архивировано в `8e793a9` 2026-08-03; в `/test` оставлен DMarket-only вывод). **Причина:** отказ от внешних оракулов (решение владельца).

### Security (June 2026 → v14.9)
- Full security audit: 18+ vulns fixed (3 Critical, 5 High, 5 Medium, 4 Low)
- Fernet encryption for API keys in memory (fixed in v14.9 — proper base64 generation)
- Health server with basic auth middleware
- SecurityAuditor redacts 20+ secret patterns
- Lock file with SHA-256 integrity hash
- `.env` backup files cleaned up (v14.9)

### Research Validated
- Kelly (1956): Position sizing — fractional Kelly as risk-mitigated growth strategy
- Avellaneda & Stoikov (2008): A-S reservation price with inventory skew
- Almgren & Chriss (2000): Slippage gate model
- Easley, López de Prado & O'Hara (2012): VPIN flow toxicity
- Cont, Cucuringu, Zhang (2021): OFI cross-impact of order flow imbalance
- Frontiers AI (2025): LSTM → 20% 6mo vs 5-10% B&H. Mil-Spec mid-tier optimal
- ScienceDirect (2025): 66.9% historical returns. Fees + volatility = main risks
- **Ранее:** внешние оракулы (`multi_source_oracle.py`, `csfloat_oracle.py`, `steam_oracle.py`, `waxpeer_oracle.py`) → заменено в торговом контуре на DMarket-only логику (`agg_prices` в `filter.py`, `resale_prod.py`, `resale_pipeline.py`) в `2b8dcc0` (2026-08-05); остаточные комментарии и `*_API_KEY` в `Config` очищены в `cb70b75`–`36de495` (2026-11-25–2026-11-26). **Причина:** стратегия только на DMarket (решение владельца).

### Environment Variables (v14.9)
New v14.9:
- `VALUE_SCAN_ENABLED=true`
- `VALUE_SCAN_MIN_PREMIUM=1.05`
- `VALUE_SCAN_MIN_PROFIT_PCT=0.5`
- `VALUE_SCAN_MIN_PROFIT_USD=0.20`

Changed v14.9:
- `STRICT_MICROSTRUCTURE_FILTERS=false`
- `OBI_ENABLED=false`
- `OFI_ENABLED=false`
- `VWAP_FILTER_ENABLED=false`
- `ORACLE_TOP_K_VALIDATE=50`
- `MIN_TOTAL_SALES=3`
- `BALANCE_RESERVE_USD=5.00`
- `FEE_RATE=0.05`

### Known Constraints (2026)
- **API Limits**: DMarket `EndpointRateLimiter` (`src/api/dmarket_api_client/rate_limiter.py`), circuit breaker at 3 consecutive failures
- **Single-venue**: Execution and market data strictly on DMarket (**Ранее:** `multi_source_oracle.py` / `csfloat_oracle.py` / `steam_oracle.py` → заменено в `filter.py`, `resale_prod.py`, `resale_pipeline.py` на DMarket `agg_prices` в `2b8dcc0` 2026-08-05; очистка остатков в `cb70b75`–`36de495` 2026-11-25–2026-11-26)
- **Balance**: Пример прошлого расчёта $43.91 → dynamic max price ~$5 (актуальный баланс запрашивается через `/balance`)


🦅 *DMarket Quantitative Engine | v14.9 | June 2026*
