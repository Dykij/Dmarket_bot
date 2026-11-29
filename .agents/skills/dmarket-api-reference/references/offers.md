# Offers & Items API Reference

**Verified against codebase & DMarket trading API v2.0.0** (`src/api/dmarket_api_client/`).

## Endpoints

### Get Market Offers
`GET /marketplace-api/v2/offers` (`src/api/dmarket_api_client/market.py:48`)
- Примечание: мёртвый эндпоинт `/exchange/v1/market/items` не используется (`src/api/dmarket_api_client/core.py:148`).

### Get User Inventory
`GET /marketplace-api/v2/user/inventory` (`src/api/dmarket_api_client/account.py:136,178`)
- Ранее: `inventory` v1 → заменено на `GET /marketplace-api/v2/user/inventory` в `08867f7` (2026-11-27).
