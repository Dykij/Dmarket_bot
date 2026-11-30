# Все операции спецификации DMarket v2.0.0

> Сгенерировано блоком владельца 2026-11-30 из встроенной спецификации `https://docs.dmarket.com/v1/swagger.html` (заголовок «DMarket trading API», 30 операций). Для API истина — спецификация, для бота — код. «Единицы» — фраза из описания операции (приоритет у фразы с «cents»), иначе «схема: поле — текст» из схем запроса или ответа 2xx. «Вызов в коде» — строковые литералы путей в `src/` без таблиц лимитов (точное совпадение для путей без параметров). При изменении спецификации перегенерировать.

| Метод | Путь | Кратко | Единицы (из спецификации) | Вызов в коде |
|---|---|---|---|---|
| GET | `/account/v1/balance` | Get account balance | The response format is in coins (cents for USD, dimoshi for DMC). | `src/api/dmarket_api_client/account.py:66` |
| GET | `/account/v1/user` | Get user profile | — | — |
| GET | `/exchange/v1/customized-fees` | List low-fee items | — | `src/api/dmarket_api_client/market.py:167`, `src/api/dmarket_api_client/market.py:211` |
| PATCH | `/exchange/v1/offers-buy` | Buy offers | The price amount format is in coins (cents for USD). | `src/api/dmarket_api_client/targets.py:80` |
| POST | `/exchange/v1/withdraw-assets` | Withdraw assets | — | — |
| POST | `/marketplace-api/v1/aggregated-prices` | Get aggregated market prices for item titles | схема: aggregatedPrices[].orderBestPrice.Currency — 3 letter currency code, USD; aggregatedPrices[].orderBestPrice.Amount — integer value in coins (cents for USD) | `src/api/dmarket_api_client/market.py:69`, `src/api/dmarket_api_client/market.py:88` (+2) |
| POST | `/marketplace-api/v1/deposit-assets` | Deposit assets | — | — |
| GET | `/marketplace-api/v1/deposit-status/{DepositID}` | Get deposit status | — | — |
| GET | `/marketplace-api/v1/targets-by-title/{game_id}/{title}` | Find buy orders (targets) by item title | схема: orders[].price — Target price in USD cents, as a decimal string (e.g. `"155000"`). | `src/api/dmarket_api_client/market.py:243` |
| POST | `/marketplace-api/v1/user-inventory/sync` | Sync inventory with Steam | — | — |
| GET | `/marketplace-api/v1/user-offers/closed` | List user closed offers | The price amount format is in USD, i.e. 0.5 is 50 cents. | `src/api/dmarket_api_client/offers.py:140` |
| GET | `/marketplace-api/v1/user-targets/closed` | List user closed targets | The price amount format is in USD, i.e. 0.5 is 50 cents. | — |
| POST | `/marketplace-api/v1/user-targets/create` | Create targets | The price amount format is in USD, i.e. 0.5 is 50 cents, "Title" - full item name. | `src/api/dmarket_api_client/targets.py:42` |
| POST | `/marketplace-api/v1/user-targets/delete` | Remove targets | — | `src/api/dmarket_api_client/targets.py:52` |
| GET | `/marketplace-api/v2/deposit-blocked-titles` | List titles blocked for deposit | — | — |
| GET | `/marketplace-api/v2/offers` | List marketplace offers | Prices are returned as integer cents. | `src/api/dmarket_api_client/market.py:48` |
| POST | `/marketplace-api/v2/offers:batchCreate` | Batch create offers | схема: requests[].priceCents — Price in USD cents, as a string (e.g. `"1599"`). A JSON number is also accepted in request | `src/api/dmarket_api_client/offers.py:74` |
| POST | `/marketplace-api/v2/offers:batchDelete` | Batch delete offers | — | `src/api/dmarket_api_client/offers.py:109` |
| POST | `/marketplace-api/v2/offers:batchUpdate` | Batch update offers | схема: requests[].priceCents — New price in USD cents, as a string (e.g. `"1599"`). A JSON number is also accepted in req | `src/api/dmarket_api_client/offers.py:95` |
| GET | `/marketplace-api/v2/p2p/deals` | List deal changes (deal feed) | схема: items[] — One deal attempt at its current state. Enum-valued fields are strings and are empty when t; items[].fine.amountCents — The fine, in USD cents. | — |
| GET | `/marketplace-api/v2/p2p/deals/{dealId}` | Get a deal | — | — |
| POST | `/marketplace-api/v2/p2p/deals/{dealId}:accept` | Accept a deal (seller) | — | — |
| POST | `/marketplace-api/v2/p2p/deals/{dealId}:cancel` | Cancel a deal (buyer) | — | — |
| POST | `/marketplace-api/v2/p2p/deals/{dealId}:createTrade` | Retry the trade offer (seller, recovery) | — | — |
| POST | `/marketplace-api/v2/p2p/deals/{dealId}:decline` | Decline a deal (seller) | — | — |
| GET | `/marketplace-api/v2/p2p/terms` | Get deal terms | — | — |
| GET | `/marketplace-api/v2/user/inventory` | List user inventory | Prices are returned as integer cents. | `src/api/dmarket_api_client/account.py:136`, `src/api/dmarket_api_client/account.py:178` |
| GET | `/marketplace-api/v2/user/offers` | List user offers | Prices are returned as integer cents. | `src/api/dmarket_api_client/offers.py:34`, `src/api/dmarket_api_client/offers.py:212` |
| GET | `/marketplace-api/v2/user/targets` | List user targets | Prices are returned as integer cents. | — |
| GET | `/trade-aggregator/v1/last-sales` | Get item sales history | схема: sales[].price — Sale price per item in USD, as a decimal string with 2 decimal places (e.g. `"1550.00"`). | `src/api/dmarket_api_client/market.py:128`, `src/api/dmarket_api_client/market.py:268` |
