# src/models/

## Назначение
Типизированные модели данных и структурные `Protocol`-контракты (Pydantic / `typing.Protocol`) для рынка DMarket, таргетов, знаний и пользователей.

## Ключевые файлы
- `src/models/market.py:PriceAmount` (строка 24), `cents_to_usd` (строка 33), `MarketItem` (строка 38), `AggregatedPrice` (строка 51), `TradeCandidate` (строка 78), `CycleStats` (строка 121): рыночные сущности и статистика цикла.
- `src/models/protocols.py:HasSQLiteConnection` (строка 20), `HasMakeRequest` (строка 47), `HasNotifier` (строка 65): протоколы зависимостей без циклических импортов.
- `src/models/target.py:Target` (строка 6), `TradingSettings` (строка 28): ордера на покупку и настройки торговли.
- `src/models/knowledge.py:KnowledgeEntry` (строка 6): запись базы знаний.
- `src/models/user.py:User` (строка 6): модель пользователя.

## Инварианты
- Единственная торговая площадка в моделях — DMarket; внешние модели не используются.
- Суммы DMarket в центах конвертируются через `cents_to_usd` (`src/models/market.py:33`, `src/utils/units.py:11`), не вручную с расходящимися коэффициентами.
- Новые зависимости между пакетами описывать через `Protocol` в `src/models/protocols.py`.

## Недавние изменения
- `7664393` (2026-11-25): актуализирован `src/models/AGENTS.md`.
- `cb70b75` (2026-11-25): Ранее: `OracleResult` в `src/models/market.py` → удалён без замены в рамках очистки под одну площадку.
- `09c6621` (2026-11-24): добавлен `cents_to_usd` в `src/models/market.py:33`.

## Открытые задачи
- Явных открытых задач в дорожной карте (`B2..B14`, `N1..N5`) по этому пакету не зафиксировано.

## Тесты
- `tests/unit/test_market_models.py`

Последнее обновление: 2026-11-29 (HEAD 913346c)
