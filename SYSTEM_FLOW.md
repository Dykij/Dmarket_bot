# SYSTEM_FLOW — DMarket Quantitative Engine (v17.3)

Актуально на 2026-11-28 (HEAD `3a1174d`). Изменения — `CHANGELOG.md`.

Логическая цепочка работы бота в режиме **v17.3 (30+ algorithms, 30+ filters, DMarket-only)**.

---

## Основной торговый цикл (~30s pipeline)

```
START CYCLE (run_cycle)
  │
  ├── 1. _stage_prepare
  │      ├── Balance check (effective = total - reserved)
  │      ├── Dynamic max price = max($5 floor, effective × 10%)
  │      ├── State Reconciliation (every 10 cycles)
  │      └── Cycle counters reset
  │
  ├── 2. _stage_scan
  │      ├── DMarket aggregated-prices (100 titles)
  │      ├── Cheapest listings fetch
  │      └── Secondary scans: float/phase, price-range, low-fee
  │
  ├── 3. _stage_prefetch
  │      ├── Bulk fee lookup (4 tiers)
  │      ├── Pump detection scan per title
  │      ├── Sales cache (for CVD/VPIN)
  │      └── Dynamic margin calculation
  │
  ├── 4. _stage_evaluate (parallel, semaphore=10)
  │      ├── Rank candidates by spread
  │      └── For each candidate: _evaluate_candidate() — 30+ filter stages
  │           ├── Pre-validation (title, itemId, price, duplicate, locked)
  │           ├── Bait detection
  │           ├── Budget & balance check
  │           ├── Dynamic price cap (balance-aware)
  │           ├── Risk gate (drawdown freeze, daily loss, pump blacklist)
  │           ├── Kelly sizing (Bayesian + EWMA, Half Kelly 50%)
  │           ├── Microstructure pipeline (15+ signals):
  │           │   OBI, OFI, VWAP, CVD, VPIN, adverse selection,
  │           │   vol regime, roll spread, Hawkes, Bollinger, DEMA,
  │           │   MACD, Hurst, HMM regime, slippage-at-risk, volume profile
  │           ├── Liquidity gate + crash detection
  │           ├── Wash trading detection
  │           ├── Volatility validation + order book depth
  │           ├── Spread/opportunity gate (DMarket-internal only)
  │           ├── Value detection layers:
  │           │   float premium, dirty BS, filler demand,
  │           │   pattern/phase, sticker value, float-date
  │           ├── Minimum margin check
  │           ├── Fee evaluation (buy + sell + withdrawal)
  │           ├── Saturation check (max same-item holdings)
  │           ├── Lock-aware inventory cap (≤80%)
  │           └── Composite microstructure score (reject if < 0.2)
  │
  ├── 5. _stage_execute
  │      ├── Slippage protection (re-verify listing prices, abort if >5%)
  │      ├── Pre-trade risk check (fee-aware)
  │      ├── Inventory cap (cumulative tracking, atomic gate)
  │      ├── PATCH /exchange/v1/offers-buy
  │      │   └── Idempotency: SHA256(item_id + price_cents)[:16]
  │      └── Response parsing → virtual inventory recording
  │
  └── 6. _stage_postprocess
         ├── Auto-resale
         │   ├── DMarket best_bid pricing (via _current_agg_prices)
         │   ├── Avellaneda-Stoikov reservation price (if enabled)
         │   ├── VWAP bands + DOM gap-aware pricing
         │   └── POST /marketplace-api/v2/offers:batchCreate
         ├── Repricing unsold offers (every 200 cycles)
         │   └── POST /marketplace-api/v2/offers:batchUpdate
         ├── Telegram notifications
         ├── Telemetry + cycle metrics
         └── State Reconciliation (periodic)
```

---

## Signal Pipeline

```
OBI DEMAND SIGNAL (primary):
  normalized_obi = (bid_count - ask_count) / (bid_count + ask_count)
  OFI = OBI_current - OBI_previous (momentum)
  demand_ratio = bid_count / ask_count (queue imbalance)
  → BUY if demand_ratio > threshold AND OFI > -0.1 AND obi_norm > -0.3

SPREAD SIGNAL (fallback):
  best_bid > best_ask × (1 + FEE_RATE + WITHDRAWAL_FEE + MIN_MARGIN)
  → Classic intra-market spread arbitrage (pure DMarket-internal)
```

---

## DMarket Data Flow

```
DMarket API (Single Source of Truth)
  POST /marketplace-api/v1/aggregated-prices → agg_prices (best_bid, best_ask, bid_count, ask_count)
  /trade-aggregator/v1/last-sales → last_sales (price, timestamp)
  GET /exchange/v1/customized-fees → bulk_fees
  GET /marketplace-api/v2/user/inventory → owned items
       │
       ▼
DMarket pricing (`src/core/target_sniping/resale_prod.py`)
  (**Ранее:** `FairPriceCalculator` (`src/api/fair_price_calculator.py`) → удалено без замены в `25aad53` (2026-11-21). **Причина:** мёртвый код, живых ссылок от точек входа нет; блок схемы ниже — историческая справка)
  │  1. Filter zero/invalid prices
  │  2. Outlier removal: min < 0.3× median, max > 2.0× median
  │  3. fair_price = median(adjusted)
  │  4. Margin tiers: vol≥100→3%, ≥50→5%, ≥20→7%, ≥5→10%, else 15%
  │  5. sell_price = fair_price × (1 + margin/100)
  │  6. Min 3% profit over buy price
  ▼
FairPriceResult { fair_price, sell_price, confidence }
```

---

## Risk Gates

```
BALANCE GATE:
  effective = max(0, balance - BALANCE_RESERVE_USD)
  max_price = max($5 floor, effective * 0.10)
  if item.price > max_price → SKIP

DRAWDOWN GATE:
  if balance < peak_balance * 0.85 → FREEZE (sell-only mode)

KELLY GATE:
  f* = win_rate - (1 - win_rate) / win_loss_ratio
  position_size = capital * 0.50 * f*  (Half Kelly)
  Adjusted by: GARCH volatility + HMM regime + entropy regime

VELOCITY GATE:
  weekly_sales / avg_balance < 0.5 → PAUSE BUYING

LOCK-AWARE CAP:
  if trade-locked items > 80% of max → SKIP new buys

HMM CRISIS GATE:
  if regime == CRISIS → HARD BLOCK ALL BUYS

PUMP DETECTOR:
  if price spike > 15% in 1h → 24h blacklist
```

---

## Execution Safety

| Control | File | Description |
|---------|------|-------------|
| Slippage Protection | `execution.py` | Re-verify listing prices; abort if >5% increase |
| Idempotency Keys | `targets.py` | SHA256(item_id + price_cents)[:16] |
| Inventory Cap | `execution.py` | Cumulative tracking prevents intra-batch overspending |
| Circuit Breaker | `backoff.py` | 5 consecutive failures → circuit OPEN |
| Stop-Loss | `position_guard.py` | Auto-sell if price drops below threshold (uses best_bid) |
| Take-Profit | `position_guard.py` | Auto-sell if price rises above threshold (uses best_bid) |

---

## API Endpoints

| Operation | Method | Endpoint |
|-----------|--------|----------|
| Buy (instant) | PATCH | `/exchange/v1/offers-buy` |
| Sell (batch) | POST | `/marketplace-api/v2/offers:batchCreate` |
| Reprice (batch) | POST | `/marketplace-api/v2/offers:batchUpdate` |
| Cancel (batch) | POST | `/marketplace-api/v2/offers:batchDelete` |
| User offers | GET | `/exchange/v1/user-offers` |
| User inventory | GET | `/marketplace-api/v2/user/inventory` |
| Aggregated prices | POST | `/marketplace-api/v1/aggregated-prices` |
| Last sales | GET | `/trade-aggregator/v1/last-sales` |
| Fees | GET | `/exchange/v1/customized-fees` |

---

## Docker Deployment

- **Multi-stage build**: Builder (Python) → Runtime (~250 MB, размер не перепроверялся)
- **Ранее:** `rustup` и `maturin` в builder → удалено без замены в `7f2bc37`.
- **Architectures**: x86_64 + aarch64/ARM64
- **Health check**: `/healthz` on port 9091
- **Persistence**: Docker volumes for `data/` (SQLite) and `logs/`
- **Memory limits**: 512 MB (main), 256 MB (Telegram)

---

🦅 *DMarket Quantitative Engine | v17.3 | 2026-08-05*
