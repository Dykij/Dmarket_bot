---
name: dmarket_get_aggregated_prices
description: 'Use when writing, reviewing or testing bot code that requests or parses aggregated prices: get_aggregated_prices, POST /marketplace-api/v1/aggregated-prices, orderBestPrice/offerBestPrice in cents, parse_aggregated_prices_from_dict, obi_collector. Development only: no live market queries. Trigger keywords: "aggregated-prices", "get_aggregated_prices", "orderBestPrice", "offerBestPrice", "парсер агрегированных цен", "obi_collector". Описывает код бота; живые запросы к API — только по фразе владельца.'
---
# dmarket_get_aggregated_prices

> Статус: сверено с кодом на HEAD `0a1e46f` (2026-11-30). Истина — код; при расхождении верь коду и сообщи владельцу.

## Где в коде
- Методы клиента: `get_aggregated_prices` (`limit`: 100, чанки по 100 `titles`) и `get_aggregated_prices_bulk` — `src/api/dmarket_api_client/market.py:52`, `src/api/dmarket_api_client/market.py:272`
- Эндпоинт `"/marketplace-api/v1/aggregated-prices"` (метод `"POST"`) — `src/api/dmarket_api_client/market.py:69`, `src/api/dmarket_api_client/market.py:88`, `src/api/dmarket_api_client/market.py:276`, `src/collector/obi_collector.py:284`
- Тело запроса `body={"limit": 100, "filter": {"game": game_id, "titles": chunk}}` (без `includeP2p`: по умолчанию `offerBestPrice` включает P2P) — `src/api/dmarket_api_client/market.py:89`
- Путь помечен в `_READ_ONLY_POST_PATHS` как POST только для чтения (безопасно повторяется при 429/5xx/таймауте) — `src/api/dmarket_api_client/core.py:104`
- Лимит запросов управляется через `EndpointRateLimiter`: для `"/marketplace-api/v1/aggregated-prices": 10.0` RPS с `SAFETY_MARGIN = 0.5` (50% = 5 RPS) — `src/api/dmarket_api_client/rate_limiter.py:93`, `src/api/dmarket_api_client/rate_limiter.py:100`
- Парсер ответа `parse_aggregated_prices_from_dict`: читает `aggregatedPrices`, `orderBestPrice` (лучшая цена на покупку/таргет, может быть привязана к атрибутам), `offerBestPrice`, `Amount`, `orderCount`, `offerCount` — `src/api/dmarket_parser.py:97`
- Pydantic-модели `PriceAmount`, `AggregatedPriceItem`, `AggregatedPriceResponse` в сборщике исторических данных — `src/analytics/historical_data/sources.py:28`, `src/analytics/historical_data/sources.py:32`, `src/analytics/historical_data/sources.py:37`

## Единицы цен
- Код трактует `Amount` как центы (строка или число) и переводит в USD — см. строки ниже.
- В `dmarket_parser.py` перевод в USD выполняется через `cents_to_usd`: `best_bid = cents_to_usd(bid_amount)` и `best_ask = cents_to_usd(ask_amount)` — `src/api/dmarket_parser.py:112`, `src/api/dmarket_parser.py:116`
- В `sources.py` парсится `int(price_data.offerBestPrice.Amount)` / `int(price_data.orderBestPrice.Amount)` и переводится в USD как `Decimal(order_price) / 100` — `src/analytics/historical_data/sources.py:147`, `src/analytics/historical_data/sources.py:148`, `src/analytics/historical_data/sources.py:156`

## Как использовать
- Использовать офлайн для работы с `get_aggregated_prices`, `parse_aggregated_prices_from_dict` и `AggregatedPriceResponse`.
- Скрипты, импортирующие код бота, запускать с `DMARKET_DATA_DIR` во временной папке до импортов и флагами `python -I -B`.

## Безопасность (обязательно)
- Не выполнять запрос к API DMarket самостоятельно. Живое чтение — только после фразы владельца «разрешаю: запрос к API DMarket <эндпоинт> (только чтение, лимит N)».
- `.env` не читать (использовать только `.env.example`).

## Справка: спецификация (не код)
- В устаревшем файле справки указан `GET /price-aggregator/v1/aggregated-prices` — `.agents/skills/dmarket-api-reference/references/pricing.md:8` (расхождение с кодом занесено в `refactor_backlog.tsv`; истина — код: `POST /marketplace-api/v1/aggregated-prices`).

## Ранее
- Прежняя версия навыка указывала `/price-aggregator/v1/aggregated-prices`; в коде `/price-aggregator/v1` не встречается (grep по src/, HEAD 0a1e46f).
- Прежняя версия навыка также указывала query-параметры `filter.game` и `filter.titles[]` вместо POST JSON-тела `filter: {"game": ..., "titles": ...}`.

## Не проверено
- Ответ живого сервера на `POST /marketplace-api/v1/aggregated-prices` (сетевые запросы не выполнялись).
