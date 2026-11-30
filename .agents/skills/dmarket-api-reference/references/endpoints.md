# Все операции спецификации DMarket v2.0.0

> Сгенерировано блоком владельца 2026-11-30 из встроенной спецификации `https://docs.dmarket.com/v1/swagger.html` (заголовок «DMarket trading API», 30 операций). Для API истина — спецификация, для бота — код. Колонка «Вызов в коде» — строковые литералы путей в `src/` без таблиц лимитов. При изменении спецификации перегенерировать.

| Метод | Путь | Кратко | Единицы (из описания спецификации) | Вызов в коде |
|---|---|---|---|---|
| GET | `/account/v1/balance` | Get account balance | Getting the current USD & DMC balance that is available for trading items / buying subscriptions. | `src/api/dmarket_api_client/account.py:66` |
| GET | `/account/v1/user` | Get user profile | — | — |
| GET | `/exchange/v1/customized-fees` | List low-fee items | — | `src/api/dmarket_api_client/market.py:167`, `src/api/dmarket_api_client/market.py:211` |
| PATCH | `/exchange/v1/offers-buy` | Buy offers | The price amount format is in coins (cents for USD). | `src/api/dmarket_api_client/targets.py:80` |
| POST | `/exchange/v1/withdraw-assets` | Withdraw assets | — | — |
| POST | `/marketplace-api/v1/aggregated-prices` | Get aggregated market prices for item titles | — | `src/api/dmarket_api_client/market.py:69`, `src/api/dmarket_api_client/market.py:88` (+2) |
| POST | `/marketplace-api/v1/deposit-assets` | Deposit assets | — | — |
| GET | `/marketplace-api/v1/deposit-status/{DepositID}` | Get deposit status | — | — |
| GET | `/marketplace-api/v1/targets-by-title/{game_id}/{title}` | Find buy orders (targets) by item title | — | `src/api/dmarket_api_client/market.py:243` |
| POST | `/marketplace-api/v1/user-inventory/sync` | Sync inventory with Steam | — | — |
| GET | `/marketplace-api/v1/user-offers/closed` | List user closed offers | The price amount format is in USD, i.e. | `src/api/dmarket_api_client/offers.py:140` |
| GET | `/marketplace-api/v1/user-targets/closed` | List user closed targets | The price amount format is in USD, i.e. | — |
| POST | `/marketplace-api/v1/user-targets/create` | Create targets | The price amount format is in USD, i.e. | `src/api/dmarket_api_client/targets.py:42` |
| POST | `/marketplace-api/v1/user-targets/delete` | Remove targets | — | `src/api/dmarket_api_client/targets.py:52` |
| GET | `/marketplace-api/v2/deposit-blocked-titles` | List titles blocked for deposit | — | — |
| GET | `/marketplace-api/v2/offers` | List marketplace offers | Prices are returned as integer cents. | `src/api/dmarket_api_client/market.py:48`, `src/api/dmarket_api_client/offers.py:74` (+2) |
| POST | `/marketplace-api/v2/offers:batchCreate` | Batch create offers | — | `src/api/dmarket_api_client/offers.py:74` |
| POST | `/marketplace-api/v2/offers:batchDelete` | Batch delete offers | — | `src/api/dmarket_api_client/offers.py:109` |
| POST | `/marketplace-api/v2/offers:batchUpdate` | Batch update offers | — | `src/api/dmarket_api_client/offers.py:95` |
| GET | `/marketplace-api/v2/p2p/deals` | List deal changes (deal feed) | — | — |
| GET | `/marketplace-api/v2/p2p/deals/{dealId}` | Get a deal | — | — |
| POST | `/marketplace-api/v2/p2p/deals/{dealId}:accept` | Accept a deal (seller) | — | — |
| POST | `/marketplace-api/v2/p2p/deals/{dealId}:cancel` | Cancel a deal (buyer) | — | — |
| POST | `/marketplace-api/v2/p2p/deals/{dealId}:createTrade` | Retry the trade offer (seller, recovery) | — | — |
| POST | `/marketplace-api/v2/p2p/deals/{dealId}:decline` | Decline a deal (seller) | — | — |
| GET | `/marketplace-api/v2/p2p/terms` | Get deal terms | — | — |
| GET | `/marketplace-api/v2/user/inventory` | List user inventory | Prices are returned as integer cents. | `src/api/dmarket_api_client/account.py:136`, `src/api/dmarket_api_client/account.py:178` |
| GET | `/marketplace-api/v2/user/offers` | List user offers | Prices are returned as integer cents. | `src/api/dmarket_api_client/offers.py:34`, `src/api/dmarket_api_client/offers.py:212` |
| GET | `/marketplace-api/v2/user/targets` | List user targets | Prices are returned as integer cents. | — |
| GET | `/trade-aggregator/v1/last-sales` | Get item sales history | — | `src/api/dmarket_api_client/market.py:128`, `src/api/dmarket_api_client/market.py:268` |
