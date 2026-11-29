# Backtester Subsystem — Subsystem Knowledge

## Назначение
`src/analytics/backtester/` — изолированный движок исторического бэктестинга торговых стратегий (без доступа к боевой БД и API).

## Ключевые файлы
- `src/analytics/backtester/engine.py:30` (`Backtester`)
- `src/analytics/backtester/strategies.py:21` (`TradingStrategy`), `:68` (`SimpleArbitrageStrategy`)
- `src/analytics/backtester/models.py:19` (`TradeType`), `:27` (`Trade`), `:60` (`Position`), `:94` (`BacktestResult`)
- `src/analytics/backtester/metrics.py:17` (`calculate_max_drawdown`), `:39` (`calculate_sharpe_ratio`)
- Фасад: `src/analytics/backtester.py` (`src/analytics/backtester/__init__.py`)

## Инварианты
- Полная изоляция от `price_db`, `profit_db` и сетевых клиентов DMarket (`engine.py` принимает готовые `PriceHistory` из `src/analytics/historical_data/`).
- Детерминизм: одинаковые входные серии должны давать идентичные метрики.
- Комиссии в бэктесте задаются явно (`Trade`/стратегия), формульные изменения в проде требуют прогона здесь.

## Недавние изменения
- **Ранее:** `walk_forward.py` → удалено без замены в `89a8078` (2026-09-14) при чистке мёртвого кода аналитики.
- `e2d81f8`, `08d7940` (2026-09-13): разделение bid/ask в `PricePoint` и исправление инверсии книги в `engine.py`.

## Открытые задачи
- Нет открытых задач роадмапа (B/N) в `src/analytics/backtester/`.

## Тесты
- `tests/unit/test_historical_sources.py`.

Последнее обновление: 2026-11-29 (HEAD 913346c)
