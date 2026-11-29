# Price Analytics Subsystem — Subsystem Knowledge

## Назначение
`src/analytics/price_analytics/` — изолированный математический пакет расчёта технических индикаторов, трендов и ликвидности (`PriceAnalytics`).

## Ключевые файлы
- `src/analytics/price_analytics/core.py:28` (`PriceAnalytics`), `src/analytics/price_analytics/__init__.py:47` (`create_price_analytics`)
- `src/analytics/price_analytics/indicators.py:18` (`_IndicatorMixin`)
- `src/analytics/price_analytics/trends.py:17` (`_TrendMixin`), `liquidity.py:16` (`_LiquidityMixin`)
- `src/analytics/price_analytics/models.py:22` (`RSIResult`), `:56` (`MACDResult`), `:157` (`PriceAnalysis`), `enums.py:8` (`Trend`)
- Фасад: `src/analytics/price_analytics.py` (вызывается из `src/core/item_intel.py`)

## Инварианты
- Строго чистые функции: никаких сетевых вызовов, обращений к `price_db` или глобальному `Config`.
- Внутри пакета не добавлять импорты из других подсистем `src.*`.

## Недавние изменения
- `5ede441` (2026-09-05): документирование подсистемы и границ изоляции (изменений логики с августа 2026 не вносилось).

## Открытые задачи
- Нет открытых задач роадмапа (B/N) в `src/analytics/price_analytics/`.

## Тесты
- Покрытие через интеграционные/общие тесты (`tests/test_price_history_and_event_shield.py`, выделенного юнит-теста пакета нет).

Последнее обновление: 2026-11-29 (HEAD 913346c)
