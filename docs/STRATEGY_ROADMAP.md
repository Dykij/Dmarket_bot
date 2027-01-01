# DMarket Bot — Strategy Roadmap

Current as of 2027-01-01 (HEAD `31e1ead7`). Current state — `docs/ARCHITECTURE.md` (`Current State`), changes — `CHANGELOG.md`.

> **Tests:** the count is not kept here; run the full suite from `AGENTS.md` (`DRY_RUN=true`)
> **Fees:** real fee per title from `customized-fees` (`src/utils/fee_utils.py:118`), 10% outside the list; live read 2026-11-28: `defaultFee` 10%, `reducedFees` 2%.
> **OBI/OFI 6-week test:** collected 2026-10-08…11-19, stopped 2026-11-21 — no economically significant signal (owner decision). Now collecting `data-v2` (collector 1.3) until 2027-02-17 00:00 UTC; then the owner approves the criteria and one backtest is run.

---

## Vision

The DMarket bot is a **spread trading engine** that:

1. **Buys** only when best_bid is above best_ask by the sell fee plus the margin
2. **Pays** the DMarket ask, lists near the best_bid after the 7-day lock, never below cost plus margin
3. **Scores** demand by Order Book Imbalance (OBI); the score does not start or stop a buy
4. **Uses only DMarket data** — **Previously:** external oracles (`oracle`, Market.CSGO, Waxpeer, CSFloat, Steam) → removed without replacement in `2b8dcc0` (2026-08-05) / `cb70b75` (2026-11-25).
5. **Compounds** capital through high-frequency, low-margin volume trading
6. **Defends** with risk gates: drawdown freeze, Kelly sizing, lock-aware cap, stop-loss/take-profit

The bot operates **only inside DMarket**, with one entry condition:
- **SPREAD** (required): best_bid > best_ask × (1 + sell fee + margin)
- **OBI demand score** (not an entry): normalized OBI, queue imbalance; a positive smoothed OBI raises the Kelly price limit

---

## Current Strategy Scope (`src/core/target_sniping/`)

- **Previously:** `oracle` (`oracle_ask`, `ORACLE_TOP_K_VALIDATE`, external CSFloat/Skinport plans) → removed without replacement in `2b8dcc0` (2026-08-05) and `cb70b75`–`36de495` (2026-11-25–2026-11-26).
- **Current execution:** `SnipingLoop` (`src/core/target_sniping/core.py:50`), buy via `PATCH /exchange/v1/offers-buy` (`src/api/dmarket_api_client/targets.py:27`), resale via `POST /marketplace-api/v2/offers:batchCreate` (`offers.py:78`), `DRY_RUN=True` (`src/config.py:241`), `FEE_RATE=0.05` (`src/config.py:42`) is not used for decisions.
- **Vault:** `src/utils/vault.py:17` (`Vault` secret storage).

*(Legacy v14.9 projection tables and external-venue plans were superseded by DMarket-only architecture in `docs/ARCHITECTURE.md`.)*

---

## Risk Disclosure

- **Trading CS2 skins involves real financial risk**
- **Value Detection is experimental** — rarity premiums may not materialize
- **Bot may lose money due to:** market volatility, trade locks, fees, liquidity, API errors, DMarket policy changes
- **Mitigations:** Spread gate after the real fee, drawdown freeze (15%), Half Kelly, reserve buffer, lock-aware cap, plus value detection that only trades items with measurable intrinsic premium
- **Keep DRY_RUN=true: only the owner enables live trading, after the backtest (`docs/deployment.md`)**


🦅 *DMarket Value Scanner | v16.2 | January 2027*

---

## Историческая версия документа (до 2026-11-29, из `fbc8663`)

> Историческая запись. Не обновляется. Факты ниже верны на дату их написания (v14.9 — июнь 2026, шапка v17.3 — 2026-08-05); многое с тех пор удалено или заменено (внешние оракулы — `2b8dcc0`, x1–x5; модули reflexion/workflow/sandbox/cot_audit перенесены в `research/` — `ae6edd7`). Текущее состояние — разделы выше, `docs/ARCHITECTURE.md` (Current State) и `CHANGELOG.md`.

## DMarket Bot — Strategy Roadmap (v17.3)

> **Last updated:** 2026-08-05
> **Status:** v17.3 OBI Demand-Based Trading — DMarket-only architecture
> **Balance:** $43.91 (real DMarket account, dynamic limits active)
> **Tests:** 190+ tests (unit + sandbox)

---

### Vision (v17.3)

The DMarket bot is a **Demand-Based Trading Engine** that:

1. **Finds** high-demand items via Order Book Imbalance (OBI) and Order Flow Imbalance (OFI)
2. **Buys** at DMarket ask, sells at DMarket best_bid (via `_current_agg_prices`)
3. **Falls back** to intra-market spread sniping for liquid items
4. **Uses only DMarket data** — external oracles (Market.CSGO, Waxpeer, CSFloat, Steam) fully removed
5. **Compounds** capital through high-frequency, low-margin volume trading
6. **Defends** with risk gates: drawdown freeze, Kelly sizing, lock-aware cap, stop-loss/take-profit

The bot operates **only inside DMarket**, using a **dual-signal pipeline**:
- **OBI DEMAND signal** (primary): normalized OBI + OFI momentum + queue imbalance
- **SPREAD signal** (secondary): best_bid > best_ask × margin

---

### v14.9 — Current State (June 2026)

#### ✅ Strategy — Value Detection Scanner (LIVE)

**Production status:** 🟢 Active with dual-signal pipeline

**Pipeline:**
```
 1. Aggregated prices batch 100 titles
 2. Oracle cache (in-memory, 5-min TTL)
 3. Fetch cheapest listings per title (parallel)
 4. VALUE SIGNAL EVALUATION (v14.9, NEW):
    - Float premium → 1.08-1.30×
    - Pattern/phase → 1.0-5.0× (Ruby, Blue Gem, Fire & Ice)
    - Sticker combo → +50-100%
    - Filler demand → 1.15×
     - est_sell = oracle_ask × rarity_mult
    - BUY if est_sell > ask × (1 + fee + margin)
 5. SPREAD FALLBACK (if value fails):
    - best_bid > best_ask × (1 + fee + margin)
 6. Execute buy → PATCH /exchange/v1/offers-buy
 7. Auto-resale at est_sell price
 8. Reprice stale every 200 cycles
```

#### Dual-Signal Architecture

| Signal | Trigger | Typical Items | Frequency |
|---|---|---|---|
| **VALUE** | rarity_mult × oracle_ask > ask × cost | Ruby, FN-0, Blue Gem, stickered | Rare but high margin (8-20%) |
| **SPREAD** | best_bid > ask × margin | Liquid skins, volatile periods | Common but lower margin (3-7%) |

---

### v14.9 New Features

#### 1. Value Detection Scanner (v14.9)

| Feature | Logic | Impact |
|---|---|---|
| Float Premium | FN-0 1.20×, dirty BS 1.30×, round 1.15× | Higher sell prices |
| Pattern Premium | Ruby 5×, Blue Gem 3×, Fire & Ice 5× | Rare item capture |
| Sticker Combo | 4× same = +100%, team match = +10% | Stickered item edge |
| Filler Tracker | 35 fillers +15% demand multiplier | Faster turnover |
| dirty BS | float > 0.95 → 1.10× | Undervalued BS skins |

#### 2. Relaxed Microstructure (v14.9)

Strict HFT filters are **off by default** for Value Scanner:
- `STRICT_MICROSTRUCTURE_FILTERS=false`
- `OBI_ENABLED=false`, `OFI_ENABLED=false`, `VWAP_FILTER_ENABLED=false`
- These can be re-enabled for hybrid trading mode

#### 3. Expanded Scan Coverage

| Parameter | v14.6 | v14.9 | Change |
|---|---|---|---|
| PRICE_RANGE_MAX_TITLES | 200 | 500 | +150% coverage |
| ORACLE_TOP_K_VALIDATE | 5 | 50 | +900% validation |
| MIN_TOTAL_SALES | 5 | 3 | More illiquid items |
| MIN_BID_ASK_COUNT | 5 | 2 | Thinner items |
| BALANCE_RESERVE_USD | $10 | $5 | Deploy more capital |
| FEE_RATE | 3% | 5% | Realistic for CS2 |

---

### The 2 Strategies (v14.9)

#### ✅ Primary — Value Scanner (NEW in v14.9)

**Status:** Production with dual-signal pipeline

**Concept:** Buy undervalued rare items, resell at rarity-adjusted price.

**Buy criteria (VALUE signal):**
```
oracle_ask × rarity_mult > ask × (1 + FEE_RATE + WITHDRAWAL_FEE + MIN_MARGIN)
```

**Examples:**
- FN-0 Doppler Ruby: oracle $120 × 5.0 = $600 fair → buy at $100 → sell at $480
- 4× Katowice Sticker: base $20 + $10 sticker value → sell at $35
- Dirty BS AK-47: oracle $15 × 1.30 = $19.50 → buy at $12 → sell at $17

**Pros:**
- Captures rare mispriced items (high margin)
- Works in flat markets (no spread needed)
- Self-reinforcing (value detection localizes premium)

**Cons:**
- Rare items are, well, rare (lower frequency)
- Requires accurate rarity premium database
- May hold inventory longer for right buyer

**Estimated margin:** 8-20% per trade
**Frequency:** Medium (depends on DMarket listings)

---

#### ✅ Secondary — Spread Sniper (LEGACY, fallback)

**Status:** Fallback when Value signal fails

**Concept:** Classic intra-market spread arbitrage.

```
best_bid > best_ask × (1 + FEE_RATE + WITHDRAWAL_FEE + MIN_MARGIN)
```

**Pros:**
- Instant execution
- No rarity assessment needed
- High frequency when market is volatile

**Cons:**
- Requires natural spread (rare in efficient markets)
- Lower margins (3-7%)
- Competitive (others also looking for spreads)

**Estimated margin:** 3-7% per trade
**Frequency:** Low-Medium

---

### Risk Management (v14.9)

#### Balance Gates
```
1. Dynamic max price: max($5.00, (balance - $5) × 0.10)
2. Reserve buffer: $5 unspendable (reduced from $10)
3. Drawdown freeze: stop buying at >15% peak drop
4. Capital velocity: min 0.5× weekly turnover (выключено с 2026-12-17)
5. Lock-aware cap: max 80% in trade-lock
6. Half Kelly: position = capital × 0.50 × f*
```

#### Per-Trade Filters
1. **Value gate:** rarity_mult × oracle_ask > ask × cost (primary)
2. **Spread gate:** best_bid > best_ask × margin (secondary/fallback)
3. **Bait detection:** rapid price changes
4. **Liquidity:** min 3 sales (relaxed)
5. **Fee validation:** profit after all fees
6. **Pump guard:** blacklist spiking items
7. **Kelly sizing:** max position size
8. **Saturation:** ≤3 same item, dynamic cap
9. **Inventory cap:** lock-aware 80% limit
10. **Drawdown freeze:** portfolio-level stop

---

### Configuration (src/config.py) — v14.9 additions

```python
# v14.9 — Value Detection Scanner
VALUE_SCAN_ENABLED = True
VALUE_SCAN_MIN_PREMIUM = 1.05
VALUE_SCAN_MIN_PROFIT_PCT = 0.5
VALUE_SCAN_MIN_PROFIT_USD = 0.20

# v14.9 — Relaxed Microstructure (disabled by default)
STRICT_MICROSTRUCTURE_FILTERS = False
OBI_ENABLED = False
OFI_ENABLED = False
VWAP_FILTER_ENABLED = False
CVD_ENABLED = False
VPIN_ENABLED = False

# v14.9 — Expanded Scan Coverage
ORACLE_TOP_K_VALIDATE = 50
PRICE_RANGE_MAX_TITLES = 500
MIN_TOTAL_SALES = 3
MIN_BID_ASK_COUNT = 2
BALANCE_RESERVE_USD = 5.00
FEE_RATE = 0.05
```

---

### Success Metrics (v14.9)

| Metric | v14.6 Target | v14.9 Projection |
|---|---|---|
| Profitable trades/day | 3-10 | 5-15 (value + spread) |
| Average margin | 5-15% | 8-20% (rarity premiums) |
| Daily profit | $0.5-3 | $1-5 (value detection adds) |
| Win rate | 78-88% | 80-90% (better filtering) |
| Max drawdown | 15% | 15% (freeze) |
| Value signal hit rate | — | 20-30% of scans |
| API calls/cycle | 8-12 | 8-12 (same) |
| Yearly projection | $300-800 | $500-1000 |

---

### Future Work

#### Short-term (1-3 months)
1. **Production testing** — DRY_RUN=false with $43.91
2. **Premium calibration** — cross-reference with CSFloat sold prices
3. **Sticker DB expansion** — Katowice 2014, Crown, Howl special handling

#### Medium-term (3-6 months)
1. **Multi-venue sell-side** — Skinport/CSFloat as secondary sell platform
2. **RL execution** — PPO agent in ABIDES simulator
3. **Cross-skin correlation** — lead-lag signals between skins

#### Long-term (6-12 months)
1. **Production canary** — $100, 2 weeks live validation
2. **HashiCorp Vault** — production-grade key storage
3. **Web UI** — dashboard for monitoring/control

---

### Risk Disclosure

- **Trading CS2 skins involves real financial risk**
- **Value Detection is experimental** — rarity premiums may not materialize
- **Bot may lose money due to:** market volatility, trade locks, fees, liquidity, API errors, DMarket policy changes
- **v14.9 mitigations:** Dual-signal pipeline, drawdown freeze (15%), Half Kelly, reserve buffer, lock-aware cap, plus value detection that only trades items with measurable intrinsic premium
- **Always start with DRY_RUN=true, test ≥48h, then enable live trading**


🦅 *DMarket Value Scanner | v14.9 | June 2026*
