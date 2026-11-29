# src/strategies/

## Назначение
Базовые абстракции торговых стратегий (`BaseStrategy`) и алгоритмическое исполнение (`TWAPExecutor`) для единственной площадки DMarket.

## Ключевые файлы
- `src/strategies/base.py:BaseStrategy` (строка 22): базовый класс стратегий (требует реализации `evaluate_opportunity`).
- `src/strategies/twap.py:TWAPExecutor` (строка 81): разбиение ордеров по времени с контролем шагов.
- `src/strategies/market_maker.py:MarketMaker` (строка 16): минимальная заглушка (`evaluate_opportunity` возвращает `{"action": "none"}`), удерживаемая только для совместимости с `resale_pipeline`.

## Инварианты
- Поддерживается только DMarket (`cross_market.py` ранее удалён — не восстанавливать и не импортировать).
- Активная Bid/Ask сетка в `MarketMaker` отключена и сведена к заглушке; логика целевых ордеров живёт в `src/core/target_sniping/`.
- Изменение формул исполнения требует полного бэктеста перед включением в прод.

## Недавние изменения
- `25aad53` (2026-11-21): Ранее: логика `MarketMaker.evaluate_opportunity` → сокращена до заглушки `{"action": "none"}` для удовлетворения абстрактного контракта `BaseStrategy` и вызова в `resale_pipeline`.
- `9355724` (2026-09-27): декомпозирован `TWAPExecutor.execute` на вспомогательные методы.

## Открытые задачи
- Явных открытых задач в дорожной карте (`B2..B14`, `N1..N5`) по этому пакету не зафиксировано.

## Тесты
- `tests/unit/test_strategies.py`
- `tests/unit/test_strategies_twap.py`

Последнее обновление: 2026-11-29 (HEAD 913346c)
