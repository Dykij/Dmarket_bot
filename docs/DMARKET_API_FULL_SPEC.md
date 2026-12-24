# API DMarket: справочник для бота

Состояние на 2026-12-24. Описаны все 30 операций спецификации «DMarket trading API» v2.0.0: единицы цен, лимиты, что использует бот и почему остальное не нужно.

**Ранее** в этом файле лежала копия документации v1.1.0 от 4 января 2026 (3994 строки, доступна в истории git). Она устарела и местами вела к ошибкам: неверный порядок строки подписи, подпись HMAC, удалённые адреса `/exchange/v1/market/items`, `/marketplace-api/v1/user-offers/create` и `/edit`.

Источники в порядке доверия:

1. Спецификация внутри страницы <https://docs.dmarket.com/v1/swagger.html>. Файл `swagger.json` рядом с ней устарел, его не использовать.
2. `tests/fixtures/dmarket_spec_v2.json` (выписка 2026-12-11, 12 адресов) и `tests/fixtures/dmarket_spec_v2_targets.json` (2026-12-24, 5 адресов заявок). По ним тесты в `tests/contract/` проверяют каждый запрос клиента.
3. Справка и блог DMarket: лимиты, комиссии, защита обмена. Прочитаны 2026-12-24.

## Подпись запроса

| Заголовок | Значение |
|---|---|
| `X-Api-Key` | открытый ключ, hex в нижнем регистре |
| `X-Sign-Date` | время unix в секундах, не старше 2 минут |
| `X-Request-Sign` | `dmar ed25519 <подпись hex>` |

Подписывается строка `МЕТОД + путь + ?параметры + тело + X-Sign-Date`, алгоритм Ed25519. Параметры входят в том виде, в каком уходят на сервер, путь входит раскодированным. Название, закодированное в пути дважды, даёт ответ 200 с данными другого предмета, поэтому `buy_orders.py` сверяет название в ответе. Код: `core.py`, `_prepare_request_params`.

CS2 обозначается `a8db`.

## Единицы цен

Самая частая причина ошибок: единицы зависят от адреса.

| Адрес | Поле | Единица |
|---|---|---|
| `GET /account/v1/balance` | `usd` | центы, строка |
| `POST /marketplace-api/v1/aggregated-prices` | `orderBestPrice.Amount`, `offerBestPrice.Amount` | центы, строка |
| `GET /marketplace-api/v2/offers`, `v2/user/offers`, `v2/user/inventory`, `v2/user/targets` | `priceCents` | центы |
| `POST /marketplace-api/v2/offers:batchCreate`, `:batchUpdate` | `priceCents` | центы |
| `PATCH /exchange/v1/offers-buy` | `price.amount` | центы, строка |
| `GET /marketplace-api/v1/targets-by-title/…` | `orders[].price` | центы, строка |
| `GET /trade-aggregator/v1/last-sales` | `sales[].price` | **доллары**, строка |
| `GET /marketplace-api/v1/user-offers/closed` | `Price.Amount`, `Fee.Amount.Amount` | **доллары**, число |
| `POST /marketplace-api/v1/user-targets/create` | `Price.Amount` | **доллары**, число |
| `GET /marketplace-api/v1/user-targets/closed` | `Price.Amount` | **доллары**, число |
| `GET /exchange/v1/customized-fees` | `minPrice`, `maxPrice`, `minAmount` | центы; `fraction` это доля, 0.02 = 2% |

## Лимиты

По справке DMarket, для запросов с ключом, в секунду: предложения рынка 10, `last-sales` 6, комиссии 110, все остальные вместе 20. Остаток приходит в заголовках `RateLimit-*`. Бот берёт от 30 до 70% лимита (`rate_limiter.py`), вместе со всплеском не превышает его ни в одну секунду и держит не больше трёх запросов одновременно. `aggregated-prices` и `offers:batch…` входят в общие 20. Для `customized-fees` в боте стоит 6, это меньше разрешённого и ничему не мешает.

## Адреса, которые вызывает бот

| Операция | Метод клиента | Файл | Что важно |
|---|---|---|---|
| `GET /account/v1/balance` | `get_real_balance` | `account.py` | живой ответ содержит ещё `usdTradeProtected`, в спецификации его нет |
| `GET /marketplace-api/v2/user/inventory` | `get_user_inventory`, `get_user_inventory_detailed` | `account.py` | `limit` 1..100 обязателен, дальше по `cursor` |
| `POST /marketplace-api/v1/aggregated-prices` | `get_aggregated_prices` | `market.py` | до 100 названий; `orderBestPrice` считает и заявки на особый float, паттерн, фазу |
| `GET /marketplace-api/v1/targets-by-title/{game_id}/{title}` | `get_ordinary_bid` | `market.py`, `buy_orders.py` | одна строка на набор атрибутов; `attributes` в спецификации без схемы |
| `GET /marketplace-api/v2/offers` | `get_market_items_v2` | `market.py` | название ищется по началу, точное совпадение проверяет бот; фильтры в `treeFilters`, в том числе `tradeLockFrom` и `tradeLockTo` в днях |
| `GET /trade-aggregator/v1/last-sales` | `get_last_sales` | `market.py` | `limit` до 20; `Offer` = куплено с витрины, `Target` = продано в заявку; `orderAttributes.isAdvanced` = заявка с условиями |
| `GET /exchange/v1/customized-fees` | `get_low_fee_items`, `get_customized_fees_all` | `fees.py` | `defaultFee` для всех, `reducedFees` по названиям со сроком и диапазоном цен |
| `PATCH /exchange/v1/offers-buy` | `buy_items` | `targets.py` | `TxPending` ещё не итог: если предмет не пришёл за 8 дней, бот закрывает запись и пишет в Telegram |
| `POST /marketplace-api/v2/offers:batchCreate` | `batch_create_offers_v2` | `offers.py` | ответ `offers[]` и `failed[]`: отказ одному предмету не отменяет остальные |
| `POST /marketplace-api/v2/offers:batchUpdate` | `batch_edit_offers_v2` | `offers.py` | то же |
| `POST /marketplace-api/v2/offers:batchDelete` | `batch_delete_offers_v2` | `offers.py` | то же |
| `GET /marketplace-api/v2/user/offers` | `get_user_offers`, `get_user_offers_v2` | `offers.py` | только активные |
| `GET /marketplace-api/v1/user-offers/closed` | `get_user_closed_offers` | `offers.py` | `Status`: successful, reverted, trade_protected |

## Готово в клиенте, торговый цикл не использует

Файл `user_targets.py`, собственные заявки на покупку. Нужны для схемы «купить заявкой, продать с витрины», которая ждёт бэктеста (`backtest/maker_scheme.py`). Вживую не вызывались. При `DRY_RUN=true` создание и удаление только имитируются.

| Операция | Метод клиента | Что важно |
|---|---|---|
| `GET /marketplace-api/v2/user/targets` | `get_user_targets` | активные и выключенные, `limit` 1..100 обязателен |
| `GET /marketplace-api/v1/user-targets/closed` | `get_user_closed_targets` | покупки по заявкам, статусы как у продаж |
| `POST /marketplace-api/v1/user-targets/create` | `create_targets` | до 100 заявок в запросе, до 100 предметов в заявке; `Attrs`: `floatPartValue`, `phase`, `paintSeed` |
| `POST /marketplace-api/v1/user-targets/delete` | `delete_targets` | ответ по каждой заявке отдельно |

Правила заявок из справки и блога DMarket:

- при нехватке баланса заявка выключается, выключенная удаляется через 7 дней;
- деньгами с мгновенной продажи и обмена заявку оплатить нельзя, купить предмет с витрины можно;
- наклейки в заявке задать нельзя;
- продают в заявку чаще всего только что внесённые предметы, они ещё под защитой обмена.

## Намеренно не подключено

| Операция | Почему |
|---|---|
| `GET /account/v1/user` | ответ содержит почту и чужие боту ключи; для торговли не нужен, а в журнал попасть не должен |
| `POST /marketplace-api/v1/deposit-assets`, `GET …/deposit-status/{DepositID}`, `GET /marketplace-api/v2/deposit-blocked-titles` | перенос предметов из Steam; бот работает только внутри DMarket |
| `POST /exchange/v1/withdraw-assets`, `POST /marketplace-api/v1/user-inventory/sync` | вывод в Steam и сверка с ним; то же |
| 7 операций `/marketplace-api/v2/p2p/…` | владелец P2P не пользуется (2026-12-24) |

P2P исключён и в самих запросах: `includeP2p: false` в `aggregated-prices` (по умолчанию там true), `offerType=dmarket` в `v2/offers`, `customized-fees` и `batchCreate`, `type: dmarket` в `offers-buy`. Чужое предложение P2P, если сервер всё же его пришлёт, бот не купит.

Удалены самим DMarket, не использовать: `POST /marketplace-api/v1/user-offers/create`, `POST …/user-offers/edit`, `DELETE /exchange/v1/offers` (31.03.2026), `/price-aggregator/v1/aggregated-prices`, `/exchange/v1/market/items`. Голого `GET /marketplace-api/v1/user-targets` в спецификации нет.

## Комиссии и защита обмена

- Комиссия продажи в CS2 обычно 2%, до 10% на дешёвых и редко продаваемых предметах, 1% на части названий. Точное значение приходит из `customized-fees`; вне списка бот считает 10%.
- Купленный предмет можно выставить сразу: на витрине он будет с отсчётом защиты, а деньги за него придут после её конца. Если обмен отменят, деньги вернутся покупателю. Бот сейчас ждёт 168 часов и выставляет после. Менять это можно только после бэктеста.
- Предложение снимается само через 6 месяцев без обновления.

## Как обновлять

Раз в месяц и перед боевым запуском сравнить список операций страницы `swagger.html` с таблицами выше. Новый адрес клиента сначала добавляется в фикстуру спецификации: без этого `test_every_used_endpoint_is_in_the_spec` не пройдёт.
