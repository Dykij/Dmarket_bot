# Analysis Subsystem — Subsystem Knowledge

## Назначение
`src/analysis/` — аналитический расчёт стакана, сезонности и фасад к `src/analysis/microstructure/` и `src/analysis/algo_pack/` (данные строго из DMarket).

## Ключевые файлы
- `src/analysis/orderbook.py:15` (`find_gap_price`), `:52` (`compute_depth_profile`), `:106` (`detect_spoofing`)
- `src/analysis/seasonal.py:32` (`get_seasonal_multiplier`), `:66` (`get_timing_multiplier`)
- `src/analysis/microstructure.py:1` — фасад к пакету `src/analysis/microstructure/`
- Вложенные пакеты: `src/analysis/algo_pack/`, `src/analysis/microstructure/`, `src/analysis/backtest/`

## Инварианты
- Чистые функции: сетевые вызовы и запросы к БД в `orderbook.py` и `seasonal.py` запрещены.
- Данные только с DMarket (`2b8dcc0`); формульные изменения не вносятся без полного бэктеста.
- Входящие потребители: `src/core/target_sniping/` (`cycle_orchestrator.py`, `demand_strategy.py`, `position_guard.py`, `microstructure_pipeline.py`, `resale.py`, `resale_prod.py`, `filter.py`, `validations.py`, `ranking.py`).

## Недавние изменения
- `8af1715` (2026-10-07): изоляция `DMARKET_DATA_DIR` в `src/analysis/backtest/` без хардкода `data/`.
- `8d7929f` (2026-08-06): раннее OBI/OFI логирование всех отсканированных позиций (survivorship bias).

## Открытые задачи
- Нет открытых задач роадмапа (B/N) в корневых файлах `src/analysis/`.

## Тесты
- `tests/unit/test_obi_ofi_pipeline.py`, `tests/unit/test_microstructure_pipeline.py`, `tests/test_algo_pack.py`.

Последнее обновление: 2026-11-29 (HEAD 913346c)
