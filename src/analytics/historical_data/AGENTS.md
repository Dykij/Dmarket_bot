# Historical Data Subsystem — Subsystem Knowledge

## Назначение
`src/analytics/historical_data/` — сбор, валидация и хранение исторических ценовых точек DMarket (`PricePoint`, `PriceHistory`) для оффлайн-аналитики и `backtester/`.

## Ключевые файлы
- `src/analytics/historical_data/collector.py:26` (`HistoricalDataCollector`)
- `src/analytics/historical_data/sources.py:48` (`collect_from_sales_history`), `:117` (`collect_from_aggregated`)
- `src/analytics/historical_data/models.py:20` (`PricePoint`), `:70` (`PriceHistory`)
- Точка импорта: `src/analytics/historical_data/__init__.py` (реэкспорт в `src/analytics/__init__.py:15`)

## Инварианты
- Использует только интерфейс `IDMarketAPI` (`sources.py:43`), сторонние площадки удалены (`2b8dcc0`).
- Не импортирует `src.db.price_history` — изолирован от боевой БД снайпера.
- При чтении DMarket `aggregated-prices` цена парсится с переводом центов в USD (`Decimal / 100`, `sources.py:156-157`).

## Недавние изменения
- `a13948f` (2026-09-16), `412f4f5` (2026-09-13): Pydantic-модели `AggregatedPriceItem` (`sources.py:32`) и разбор вложенных `{Currency, Amount}`.
- `41dc4f9`, `7c041ac` (2026-09-15): сужение и уточнение перехвата исключений в `sources.py:110`.

## Открытые задачи
- Нет открытых задач роадмапа (B/N) в `src/analytics/historical_data/`.

## Тесты
- `tests/unit/test_historical_sources.py`.

Последнее обновление: 2026-11-29 (HEAD 913346c)
