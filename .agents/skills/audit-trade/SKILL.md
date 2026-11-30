---
name: audit-trade
description: 'Use when writing, reviewing or testing bot code that runs pre-trade risk, balance, drawdown, margin and trend checks: pre_trade_check, RiskManager, effective_balance, net_margin_pct. Development only: no live API or trading actions. Trigger keywords: "pre_trade_check", "RiskManager", "risk_manager.py", "drawdown_freeze", "net_margin_pct", "effective_balance". Описывает код бота; живые запросы к API — только по фразе владельца.'
---
# audit-trade

> Статус: сверено с кодом на HEAD `818222a` (2026-11-30). Истина — код; при расхождении верь коду и сообщи владельцу.

## Где в коде
- Проверка бюджета и баланса в фильтре: `if base_price > self.buy_budget or base_price > current_balance:` — `src/core/target_sniping/filter.py:88`
- Пре-трейд ворота риска `self.risk.pre_trade_check` (вызывается в фильтре перед допуском кандидата) — `src/core/target_sniping/filter.py:109`
- Проверки в `RiskManager`: `effective_balance` (`current_equity_usd - BALANCE_RESERVE_USD` на `src/risk/risk_manager.py:252`), drawdown freeze (`_is_drawdown_freeze_enabled()`, `src/risk/risk_manager.py:280`), жёсткий стоп `max_drawdown_pct` (`src/risk/risk_manager.py:296`), мягкий стоп `soft_halt_drawdown_pct` (`src/risk/risk_manager.py:308`)
- Проверка чистой прибыли после комиссий: `net_margin_pct = ((list_price - base_price) / base_price - total_fee_rate) * 100` (`if net_margin_pct <= 0:` отклоняется) — `src/core/target_sniping/filter.py:625-626`
- Учёт тренда: буст/штраф `score` за тренд в ранжировании (`src/core/target_sniping/ranking.py:104-112`), проверка `is_uptrend` в стратегии спроса (`src/core/target_sniping/demand_strategy.py:304`), `DEMA` crossover в микроструктурном пайплайне (`src/core/target_sniping/microstructure_pipeline.py:235`)

## Тесты
- Тесты блокировки покупок при drawdown freeze и проверки баланса: `test_drawdown_freeze_blocks_buys`, `test_drawdown_healthy_allows`, `test_balance_gate_skips_expensive_items` — `tests/unit/test_core_sniping_loop.py:172`, `tests/unit/test_core_sniping_loop.py:188`, `tests/unit/test_core_sniping_loop.py:206`
- Тесты порога чистой маржи `TestNetMarginGate` — `tests/unit/test_net_margin_gate.py:10`
- Тесты выполнения и риск-гейта: `TestCircuitBreaker`, `test_no_risk_attribute_skips_equity_update` — `tests/unit/test_execution.py:395`, `tests/unit/test_execution.py:839`

## Как использовать
- Использовать офлайн для ревью и тестирования логики пре-трейд проверок (`filter.py`, `risk_manager.py`, `ranking.py`).
- Скрипты, импортирующие код бота, запускать с `DMARKET_DATA_DIR` во временной папке до импортов и флагами `python -I -B`.

## Безопасность (обязательно)
- Не выполнять запрос к API DMarket самостоятельно. Живое чтение — только после фразы владельца «разрешаю: запрос к API DMarket <эндпоинт> (только чтение, лимит N)».
- Запись на сервер не выполнять никогда; `DRY_RUN=true` не снимать.
- `.env` не читать (использовать только `.env.example`).

## Ранее
- Прежняя версия навыка ссылалась на исторический документ `SOUL.md` и несуществующие инструменты `dmarket_api_balance` и `dmarket_api_price_history` (0 вхождений в `src/`, HEAD `818222a`).

## Не проверено
- Живой прогон торгового цикла с реальным балансом (запрещено).
