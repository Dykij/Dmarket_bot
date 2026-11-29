# Target Sniping — Subsystem Knowledge

## Назначение
`src/core/target_sniping/` — единственный торговый контур бота: 6-этапный цикл снайпинга DMarket (`Prepare → Scan → Prefetch → Evaluate → Execute → Postprocess`).

## Ключевые файлы
- `src/core/target_sniping/core.py:49` (`SnipingLoop`), `cycle_orchestrator.py:52` (`CycleOrchestrator`), `scheduler.py:48` (`_SchedulerMixin`)
- `scanner.py:21` (`_ScannerMixin`), `filter.py:35` (`_FilterMixin`), `ranking.py:168` (`rank_candidates_by_spread`), `validations.py:20`, `demand_strategy.py:103`, `underpriced.py:30`
- `execution.py:32` (`_ExecutionMixin`), `position_guard.py:71` (`_PositionGuardMixin`), `inventory.py:21` (`_InventoryMixin`)
- `resale.py:43` (`_ResaleMixin`), `resale_prod.py:151`, `resale_dry.py:29`, `resale_pricing.py:13` (`calculate_list_price`), `pricing.py:128`

## Инварианты
- `DRY_RUN=True` (`src/config.py:236`); не снимать без явного подтверждения.
- `pre_trade_check()` в PROD — бинарный гейт (`filter.py:109` / `risk_manager.py`); `adjusted_size_usd` не возвращается и не применяется (`2dc2276`, см. также `execution.py`).
- `exclusive` (keep-forever) не продаются автоматически в `check_stop_losses`/`check_take_profits` (`position_guard.py:94`) и `auto_resale` (`resale.py:108`, `b852a87`).
- Перевод центы/доллары строго через `cents_to_usd`/`usd_to_cents` (`src/utils/units.py:11,16`, `bb0bdc6`).
- Использовать только данные DMarket (`2b8dcc0`); формулы/пороги в `pricing.py`/`demand_strategy.py`/`filter.py` не менять без полного бэктеста.
- Закрыто (не возвращать): `successful_titles` → `successful_offer_ids` (`72e25da`), `TxFailed` fail-closed (`67f3124`), slippage fail-closed (`50edab6`), `has_reference_discount` удалена (`21e489a`).

## Недавние изменения
- `3b9ed83`, `b852a87` (2026-11-27): защита `exclusive` в стоп-лоссе/тейк-профите, честный `/liquidate` по `best_bid` без `×0.95`.
- `bb0bdc6` (2026-11-24): унификация центы/USD в `execution.py`, `filter.py`, `ranking.py`, `scanner.py`.
- **Ранее:** `src/core/target_sniping.py` (shim) → удалено без замены в `db23378` (2026-07-14); **Ранее:** `value_pipelines.py` → архивировано в `src/_archived/` без замены в `1055ff9` (2026-08-02).

## Открытые задачи
- **B2:** `resale.py:67` — `unlocked_idle` читается до синхронизации продаж и статусов инвентаря.
- **B4-rest:** синхронная БД в async в `filter.py:96,266,620` и `resale.py:66-67,163,215,265`.
- **B5:** чтение риск-лимитов через `os.getenv` в `core.py:104-107` и `cycle_orchestrator.py:112`.
- **B6 / B8 / B14:** `MIN_SPREAD_PCT` в `scheduler.py:181-188` без границ; `except Exception` (S110/BLE001) в `cycle_orchestrator.py:93`; синхронный `Path` I/O в `scheduler.py:125,129`.
- **N1 / N3 / N5:** demand-стоп мёртв (`position_guard.py:123` ждёт `strategy=="demand"`); `_get_price_db` в `position_guard.py:33`; `_skip_if_locked` при `finalization_time <= 0` в `inventory.py:125-128`.

## Тесты
- `tests/unit/test_execution.py`, `tests/unit/test_position_guard.py`, `tests/unit/test_filter.py`, `tests/unit/test_cycle_orchestrator.py`, `tests/unit/test_resale_prod.py`, `tests/unit/test_sel3_sell_paths.py`, `tests/unit/test_inventory.py`.

Последнее обновление: 2026-11-29 (HEAD 913346c)
