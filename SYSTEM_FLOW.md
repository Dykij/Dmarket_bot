# SYSTEM_FLOW — DMarket Quantitative Engine (v16.2)

Актуально на 2027-01-01 (HEAD `31e1ead7`). Изменения — `CHANGELOG.md`.

Логическая цепочка работы бота (только DMarket). Пометка `[off]` — шаг по умолчанию выключен в `src/config.py`.

---

## Основной торговый цикл (~30s pipeline)

```
START CYCLE (run_cycle)
  │
  ├── 1. _stage_prepare
  │      ├── Balance check (effective = total - reserved)
  │      ├── Dynamic max price = max($5 floor, effective × 10%)
  │      ├── State Reconciliation (every 20 cycles)
  │      └── Cycle counters reset
  │
  ├── 2. _stage_scan
  │      ├── DMarket aggregated-prices (40 TRACKED_TITLES + held and found items)
  │      ├── Cheapest listings fetch
  │      └── Secondary scans: float/phase, price-range, low-fee
  │
  ├── 3. _stage_prefetch
  │      ├── Reduced fee list refresh (customized-fees; other titles cost 10%)
  │      ├── Pump detection scan per title
  │      ├── Sales cache (for CVD/VPIN)
  │      └── Dynamic margin calculation
  │
  ├── 4. _stage_evaluate (parallel, semaphore=10)
  │      ├── Rank candidates by spread
  │      └── For each candidate: _evaluate_candidate():
  │           ├── Pre-validation (title, itemId, price, duplicate, locked)
  │           ├── Bait detection
  │           ├── Budget & balance check
  │           ├── Dynamic price cap (balance-aware)
  │           ├── Risk gate (drawdown freeze, daily loss, pump blacklist)
  │           ├── Kelly sizing (Bayesian + EWMA, Half Kelly 50%)
  │           ├── [off] Microstructure pipeline (STRICT_MICROSTRUCTURE_FILTERS=False):
  │           │   OBI, queue imbalance, VWAP, CVD, VPIN, adverse selection,
  │           │   vol regime, roll spread, Hawkes, Bollinger, DEMA,
  │           │   MACD, Hurst, HMM regime
  │           ├── Daily spend limit + crash detection (liquidity filter is [off])
  │           ├── Wash trading detection
  │           ├── Volatility validation
  │           ├── Spread gate: best_bid > best_ask + fee + margin (the only entry condition)
  │           ├── Value detection layers:
  │           │   float premium, dirty BS, filler demand,
  │           │   pattern/phase, sticker value, float-date
  │           ├── Minimum margin check
  │           ├── Fee evaluation (sell + withdrawal; the buyer pays no fee)
  │           ├── Saturation check (max same-item holdings)
  │           ├── Lock-aware inventory cap (≤80%)
  │           └── [off] Composite microstructure score (reject if < 0.2)
  │
  ├── 5. _stage_execute
  │      ├── Slippage protection (re-verify listing prices, abort if >5%)
  │      ├── Pre-trade risk check (fee-aware)
  │      ├── Inventory cap (cumulative tracking, atomic gate)
  │      ├── PATCH /exchange/v1/offers-buy
  │      │   └── No idempotency key; a buy_intents row is written first (live only)
  │      └── Response parsing → virtual inventory recording
  │
  └── 6. _stage_postprocess
         ├── Auto-resale
         │   ├── DMarket best_bid pricing (via _current_agg_prices)
         │   ├── Avellaneda-Stoikov reservation price (if enabled)
         │   ├── VWAP bands + DOM gap-aware pricing (if enabled)
         │   └── POST /marketplace-api/v2/offers:batchCreate
         ├── Repricing unsold offers (every 60 cycles)
         │   └── POST /marketplace-api/v2/offers:batchUpdate
         ├── Telegram notifications
         ├── Telemetry + cycle metrics
         └── Equity update for the drawdown limits
```

---

## Signal Pipeline

```
OBI DEMAND SCORE (does not start a buy):
  normalized_obi = (bid_count - ask_count) / (bid_count + ask_count)
  OFI = OBI_current - OBI_previous (momentum)
  demand_ratio = bid_count / ask_count (queue imbalance)
  → computed only when the spread is missing; such a candidate is then rejected by the spread gate
  → positive OFI raises the Kelly price limit; OFI < -0.1 halves the score

SPREAD CONDITION (the only entry):
  best_bid > best_ask × (1 + sell_fee + WITHDRAWAL_FEE + MIN_MARGIN), sell_fee = get_sell_fee_rate(title, price)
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
  if equity (cash + inventory) < peak * 0.95 → soft halt, no buys; < peak * 0.85 → FREEZE (sell-only mode)

KELLY GATE:
  f* = win_rate - (1 - win_rate) / win_loss_ratio
  position_size = capital * 0.50 * f*  (Half Kelly)
  Adjusted by: EWMA volatility of the title, positive OFI

VELOCITY GATE [off]:
  weekly_sales / avg_balance < 0.5 → PAUSE BUYING

LOCK-AWARE CAP:
  if locked value + price > 80% of effective balance → SKIP new buys

HMM CRISIS GATE [off]:
  if regime == CRISIS → HARD BLOCK ALL BUYS

PUMP DETECTOR:
  if price spike > 15% in 1h → 24h blacklist
```

---

## Execution Safety

| Control | File | Description |
|---------|------|-------------|
| Slippage Protection | `execution.py` | Re-verify listing prices; abort if >5% increase |
| Buy Intent | `execution.py` | Live only: a `buy_intents` row is written before the request; idempotency keys do not exist in the API |
| Inventory Cap | `execution.py` | Cumulative tracking prevents intra-batch overspending |
| Circuit Breaker | `backoff.py` | 5 consecutive failures → circuit OPEN |
| Stop-Loss | `position_guard.py` | Auto-sell when the lowest ask falls 5% below the buy price (after the 7-day lock) |
| Take-Profit | `position_guard.py` | Auto-sell if price rises above threshold (uses best_bid) |

---

## API Endpoints

| Operation | Method | Endpoint |
|-----------|--------|----------|
| Buy (instant) | PATCH | `/exchange/v1/offers-buy` |
| Sell (batch) | POST | `/marketplace-api/v2/offers:batchCreate` |
| Reprice (batch) | POST | `/marketplace-api/v2/offers:batchUpdate` |
| Cancel (batch) | POST | `/marketplace-api/v2/offers:batchDelete` |
| User offers | GET | `/marketplace-api/v2/user/offers` |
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

🦅 *DMarket Quantitative Engine | v16.2 | 2027-01-01*
