# DMarket Bot — Strategy Roadmap

Current as of 2026-11-29 (HEAD `fbc8663`). Current state — `docs/ARCHITECTURE.md` (`Current State`), changes — `CHANGELOG.md`.

> **Tests:** 1912 passed (`DRY_RUN=true`)
> **Fees:** `FEE_RATE = 0.05` (`src/config.py:42`, `src/utils/fee_utils.py:28`); F5.1 live observation on `customized-fees` (`src/utils/fee_schedule.py:20`, `26f4843`): `defaultFee` 10%, `reducedFees` 2% (observe-only).
> **OBI/OFI 6-week test:** collected 2026-10-08…11-19, stopped 2026-11-21 — no economically significant signal (owner decision).

---

## Vision (v17.3)

The DMarket bot is a **Demand-Based Trading Engine** that:

1. **Finds** high-demand items via Order Book Imbalance (OBI) and Order Flow Imbalance (OFI)
2. **Buys** at DMarket ask, sells at DMarket best_bid (via `_current_agg_prices`)
3. **Falls back** to intra-market spread sniping for liquid items
4. **Uses only DMarket data** — **Previously:** external oracles (`oracle`, Market.CSGO, Waxpeer, CSFloat, Steam) → removed without replacement in `2b8dcc0` (2026-08-05) / `cb70b75` (2026-11-25).
5. **Compounds** capital through high-frequency, low-margin volume trading
6. **Defends** with risk gates: drawdown freeze, Kelly sizing, lock-aware cap, stop-loss/take-profit

The bot operates **only inside DMarket**, using a **dual-signal pipeline**:
- **OBI DEMAND signal** (primary): normalized OBI + OFI momentum + queue imbalance
- **SPREAD signal** (secondary): best_bid > best_ask × margin

---

## Current Strategy Scope (`src/core/target_sniping/`)

- **Previously:** `oracle` (`oracle_ask`, `ORACLE_TOP_K_VALIDATE`, external CSFloat/Skinport plans) → removed without replacement in `2b8dcc0` (2026-08-05) and `cb70b75`–`36de495` (2026-11-25–2026-11-26).
- **Current execution:** `SnipingLoop` (`src/core/target_sniping/core.py:49`), buy via `PATCH /exchange/v1/offers-buy` (`src/api/dmarket_api_client/targets.py:80`), resale via `POST /marketplace-api/v2/offers:batchCreate` (`offers.py:74`), `DRY_RUN=True` (`src/config.py:236`), `FEE_RATE=0.05` (`src/config.py:42`).
- **Vault:** `src/utils/vault.py:17` (`Vault` secret storage).

*(Legacy v14.9 projection tables and external-venue plans were superseded by DMarket-only architecture in `docs/ARCHITECTURE.md`.)*

---

## Risk Disclosure

- **Trading CS2 skins involves real financial risk**
- **Value Detection is experimental** — rarity premiums may not materialize
- **Bot may lose money due to:** market volatility, trade locks, fees, liquidity, API errors, DMarket policy changes
- **v14.9 mitigations:** Dual-signal pipeline, drawdown freeze (15%), Half Kelly, reserve buffer, lock-aware cap, plus value detection that only trades items with measurable intrinsic premium
- **Always start with DRY_RUN=true, test ≥48h, then enable live trading**


🦅 *DMarket Value Scanner | v14.9 | June 2026*