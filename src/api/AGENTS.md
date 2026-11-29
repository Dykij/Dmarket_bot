# API Subsystem — Subsystem Knowledge

## Назначение
`src/api/` — корневой слой парсинга JSON-ответов DMarket, построения свечей и health-чеков; HTTP-клиент вынесен в `src/api/dmarket_api_client/`.

## Ключевые файлы
- `src/api/dmarket_parser.py:40` (`parse_aggregated_prices`), `:97` (`parse_aggregated_prices_from_dict`) — чистый Python (`orjson` при наличии, `cents_to_usd`)
- `src/api/candle_builder.py:31` (`Candle`), `:57` (`CandleBuilder`)
- `src/api/health.py:10` (`HealthCheckResult`), `:24` (`check_database`), `:42` (`check_dmarket_api`)
- `src/api/exceptions.py:10` (`RateLimitException`)
- Вложенный клиент: `src/api/dmarket_api_client/` (см. `src/api/dmarket_api_client/AGENTS.md`)

## Инварианты
- Парсинг цен `aggregated-prices` переводит центы в USD через `cents_to_usd` (`src/api/dmarket_parser.py:3`, `09c6621`).
- Утилиты верхнего уровня (`dmarket_parser.py`, `candle_builder.py`, `health.py`) не зависят от торговой логики `src/core/`.

## Недавние изменения
- **Ранее:** нативное расширение `Cargo.toml`/`lib.rs` → удалено без замены в `7f2bc37` (2026-11-28); парсинг только на Python (`dmarket_parser.py:40`, `3a1174d`).
- **Ранее:** `src/api/fair_price_calculator.py` → удалено без замены в `25aad53` (2026-11-21) как мёртвый код.
- `09c6621` (2026-11-24): перевод центы/доллары в `dmarket_parser.py` через `src/utils/units.py:11`.

## Открытые задачи
- Детали клиента DMarket (B10, B11–B13) см. в `src/api/dmarket_api_client/AGENTS.md`.

## Тесты
- `tests/unit/test_units_call_sites.py`, `tests/unit/test_rs2_no_rust.py`, `tests/unit/test_candle_builder.py`, `tests/api/test_api_health_check.py`.

Последнее обновление: 2026-11-29 (HEAD 913346c)
