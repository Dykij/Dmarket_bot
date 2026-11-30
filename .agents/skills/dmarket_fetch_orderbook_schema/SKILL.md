---
name: dmarket_fetch_orderbook_schema
description: 'Use when writing, reviewing or testing bot code that models DMarket responses: msgspec structs in src/models/market.py, Pydantic models in src/analytics/historical_data/sources.py, src/api/dmarket_parser.py. Development only. Trigger keywords: "схема ответов", "json schema", "pydantic", "msgspec", "модели DMarket". Описывает код бота; живые запросы к API — только по фразе владельца.'
---
# dmarket_fetch_orderbook_schema

> Статус: сверено с кодом на HEAD `0a1e46f` (2026-11-30). Истина — код; при расхождении верь коду и сообщи владельцу.

## Где в коде
- В коде нет отдельного API-эндпоинта для загрузки JSON-схемы; структуры данных заданы локальными моделями и парсерами.
- `msgspec.Struct` модели в `src/models/market.py`: `PriceAmount` (`amount`, `currency`), `MarketItem`, `AggregatedPrice` — `src/models/market.py:24`, `src/models/market.py:38`, `src/models/market.py:51`
- Pydantic `BaseModel` модели для агрегированных цен в `sources.py`: `PriceAmount`, `AggregatedPriceItem`, `AggregatedPriceResponse` — `src/analytics/historical_data/sources.py:28`, `src/analytics/historical_data/sources.py:32`, `src/analytics/historical_data/sources.py:37`
- Парсер агрегированных цен: `parse_aggregated_prices` и `parse_aggregated_prices_from_dict` — `src/api/dmarket_parser.py:40`, `src/api/dmarket_parser.py:97`
- Сканирование офферов рынка выполняется через `get_market_items_v2` на `GET /marketplace-api/v2/offers` — `src/api/dmarket_api_client/market.py:27`, `src/api/dmarket_api_client/market.py:48`

## Единицы цен
- В `PriceAmount.usd` строка центов переводится в USD через `cents_to_usd(int(self.amount))` — `src/models/market.py:33`
- В `parse_aggregated_prices_from_dict` `Amount` из `orderBestPrice` и `offerBestPrice` переводится через `cents_to_usd` — `src/api/dmarket_parser.py:112`, `src/api/dmarket_parser.py:116`
- В `sources.py` `Amount` переводится как `Decimal(order_price) / 100` и `Decimal(offer_price) / 100` — `src/analytics/historical_data/sources.py:156`, `src/analytics/historical_data/sources.py:157`

## Как использовать
- Использовать офлайн для сверки полей Pydantic и `msgspec.Struct` моделей перед написанием парсеров или тестов.
- Скрипты, импортирующие код бота, запускать с `DMARKET_DATA_DIR` во временной папке до импортов и флагами `python -I -B`.

## Безопасность (обязательно)
- Не выполнять запрос к API DMarket самостоятельно. Живое чтение — только после фразы владельца «разрешаю: запрос к API DMarket <эндпоинт> (только чтение, лимит N)».
- `.env` не читать (использовать только `.env.example`).

## Справка: спецификация (не код)
- Эндпоинт рыночных офферов: `GET /marketplace-api/v2/offers` — `.agents/skills/dmarket-api-reference/references/offers.md:8`

## Ранее
- Прежняя версия навыка ссылалась на «актуальную API-схему» без указания реальных моделей (`msgspec.Struct` и Pydantic) и парсеров в коде.

## Не проверено
- Соответствие всех полей локальных моделей полной live-схеме Swagger (`docs.dmarket.com/v1/swagger.html`) без сетевого запроса.
