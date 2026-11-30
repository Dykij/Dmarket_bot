# Targets (Buy Orders) API Reference

**Сверено** со встроенной спецификацией v2.0.0 в `https://docs.dmarket.com/v1/swagger.html` (заголовок «DMarket trading API») 2026-11-30. `swagger.json` устарел — не использовать.

## Endpoints

### Create Target
`POST /marketplace-api/v1/user-targets/create`

### Cancel Target (Delete)
`POST /marketplace-api/v1/user-targets/delete`
*Note: This is the correct endpoint to cancel an active target, not /close.*

### Get User Targets (Active)
`GET /marketplace-api/v2/user/targets` — цены целыми центами (спецификация). Код бота вызывает `GET /marketplace-api/v1/user-targets` (`src/api/dmarket_api_client/targets.py:93`), которого в спецификации нет.

### Get Closed Targets
`GET /marketplace-api/v1/user-targets/closed`
*Note: Returns a list of historical/closed targets, this is NOT an endpoint to cancel an order.*

## Ранее
- Прежняя версия справочника указывала `GET /marketplace-api/v1/user-targets`; в спецификации v2.0.0 этого пути нет, список таргетов — `GET /marketplace-api/v2/user/targets` (сверено 2026-11-30). Код всё ещё вызывает v1 (`src/api/dmarket_api_client/targets.py:93`).
