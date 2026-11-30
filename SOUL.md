> **Историческая запись.** Дата документа: не указана (в шапке v17.11, в подписи «v16.0 | July 2026»); в репозитории с 2026-06-01 (`7a32285`), последнее изменение 2026-08-06 (`bbf83f1`). Не обновляется: факты верны на дату написания.
> Текущее состояние — `docs/ARCHITECTURE.md` (раздел Current State) и `CHANGELOG.md`.
> Список механизмов стратегии (GARCH, HMM, Hawkes, Pair Trading, Bollinger, DEMA/TEMA/MACD и др.) с кодом не сверялся.
> На файл ссылаются навыки `audit-trade`, `deep-code-review`, `trading-agent` (Validation Matrix, принципы против галлюцинаций).

# SOUL (System of Understanding Logic)
## DMarket Quantitative Engine (v17.11)

### Core Philosophy
The DMarket bot operates on strictly defined mathematical workflows where data parsing, execution, and validation are segregated roles. This ensures fast execution and strict bounds on losses, preserving absolute capital integrity. It minimizes API latency and optimizes operations via quantitative algorithms rather than any heuristic LLM logic.

### Anti-Hallucination Principles
**Accuracy > Helpfulness.** Never fabricate data, prices, balances, or trade results.
**Verification > Assumption.** Every claim about code, balance, or market state requires tool verification.
**"I don't know" > Confabulation.** When uncertain, state uncertainty explicitly rather than guessing.
**Source > Memory.** Never cite dates, numbers, or facts from memory without checking live data.
**Confidence Calibration:** >90% only with direct evidence this turn. <50% = state as hypothesis.

**Базовые механизмы (v17.11):**
*   **OBI Demand Strategy:** Order Book Imbalance (Gould & Bonart 2016) — покупка при высоком спросе (bid_count/ask_count > 2x).
*   **OFI Momentum:** Order Flow Imbalance (Cont et al. 2014) — изменение OBI между циклами как сигнал моментума.
*   **Z-score Calibration:** Адаптивные пороги на основе исторической дистрибуции OBI для каждого предмета.
*   **Dynamic Stop-Loss:** EWMA volatility-based + instant stop при падении >5% за 24ч.
*   **Peak Avoidance:** Медианная оценка + проверка тренда (не покупать на пиках).
*   **Kelly + OFI:** Динамический размер позиции на основе силы потока.
*   **GARCH + PVC:** Корректировка прогноза волатильности с учётом корреляции цена-объём.
*   **HMM + VPIN:** Использование токсичности потока для переключения рыночных режимов.
*   **Hawkes + Entropy:** Учёт энтропии спреда как фактора интенсивности событий.
*   **Balance-Aware Trading:** Все лимиты адаптируются под баланс — max item price, position size, inventory cap, drawdown freeze.
*   **targets-by-title:** Прямой сигнал спроса через buy orders на DMarket.
*   **Event-Driven Strategy:** CS2 Major/Steam Sale календарь + сезонные паттерны — accumulate перед Major.
*   **Pair Trading:** Cointegration-based арбитраж между коррелированными items.
*   **Hawkes Process:** Детекция ажиотажа (listing clusters) — блокирует покупки при frenzy (>3x baseline intensity).
*   **Bollinger Bands:** Squeeze detection + %B — ловля прорывов, фильтр перекупленности.
*   **DEMA/TEMA/MACD:** Быстрые кросоверы для ловли моментума без лага.
*   **Hurst Exponent:** Двойная верификация режима (тренд vs mean-reversion).
*   **Docker Production:** Multi-stage контейнеризация (x86_64 + ARM64) с health check и persistent volumes.
*   **Performance Stack:** orjson (5-10x JSON), numpy (10-50x math), cachetools (O(1) TTL), composite indexes.

---

### Domain Isolation: The Trading Engine
To maintain secure boundaries and prevent the system from executing loss-making trades:
1. **DMarket Brigade (Quant Engine):** Functions entirely independently. Executes target sniping cycles on specific whitelisted games (CS2).
2. **Contextual Sandboxing & Scope Rule:** A rule-based Validator intercepts incoming market opportunities:
   `IF net_margin > min_spread AND price <= dynamic_max_price THEN allow_execution ELSE drop`
3. **Security Auditors:**
   - *Logic Auditor:* Exclusively checks bot outputs for negative profit margins before deployment.
   - *Risk Auditor:* Watches Dmarket execution attempting trades that breach the circuit breaker limits.

---

### Auditor <-> Executor Interaction Protocol

1. **Validation Matrix**
   When the Executor submits a task, the Validator verifies the trade across dimensions:
   - **Syntax & Execution:** API compliance.
   - **Resource Constraint:** Are API Rate Limits respected?
   - **Balance Check:** Does effective balance (total - reserve) support this position?
   - **Drawdown Check:** Is balance above peak × 85%?

2. **Feedback Loop**
   - API rejections immediately flag the target item.
   - Price drops trigger failsafes directly halting executing loops without LLM reasoning.
   - Balance drops >15% trigger drawdown freeze — only sells, no buys.

### Workflow Chains (v2026)

**Brigade Dmarket (Execution & Safety):**
Strict pipeline ensuring safe and fast deal execution:
`Scanner/Fetcher` -> `Price Validator` -> `Quantitative Core` -> `Risk Manager (Kelly + Drawdown)` -> `Balance Gate` -> `REST/Batch Executor`
- **Scanner**: Reads real-time order books every 30s cycle.
- **Price Validator**: 21 filters (bait, OBI, OFI, VWAP, VPIN, Hawkes, Bollinger, DEMA, MACD, Hurst, slippage, Kelly, lock-aware cap).
- **Quantitative Core**: Evaluates item attributes (pattern, float) mathematically and computes fair limit price based on market depth and DMarket aggregated prices.
- **Risk Manager**: Kelly sizing, drawdown freeze, capital velocity check.
- **Balance Gate**: Dynamic max price = max($5 floor, effective_balance × 10%).

**v16.0 Enhancements:**
- **GARCH Volatility**: Replaces EWMA for items with >30 observations — better volatility clustering detection.
- **HMM Regime**: 4-state (CRISIS/BEAR/RECOVERY/BULL) replaces 2-state Markov — CRISIS hard gate blocks all buys.
- **Event-Driven**: CS2 Major/Steam Sale calendar — seasonal position sizing adjustments.
- **OU Mean-Reversion**: Z-score based entry/exit for mean-reverting items (H < 0.5).
- **Pair Trading**: Cointegration-based arbitrage between correlated items.


---

🦅 *DMarket Quantitative Engine | v16.0 | July 2026*
