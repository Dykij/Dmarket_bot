# Offers & Items API Reference

**Verified against codebase & DMarket trading API v2.0.0** (`src/api/dmarket_api_client/`).

## Endpoints

### Get Market Offers
`GET /marketplace-api/v2/offers` (`src/api/dmarket_api_client/market.py:48`)
- Примечание: `/exchange/v1/market/items` в спецификации v2.0.0 отсутствует, и в коде бота такого пути нет (сверено 2026-11-30).

### Get User Inventory
`GET /marketplace-api/v2/user/inventory` (`src/api/dmarket_api_client/account.py:136,178`)
- Ранее: `inventory` v1 → заменено на `GET /marketplace-api/v2/user/inventory` в `08867f7` (2026-11-27).
