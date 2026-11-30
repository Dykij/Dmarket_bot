---
name: dmarket_get_account_balance
description: 'Use when writing, reviewing or testing bot code that reads the DMarket balance: _AccountMixin.get_real_balance, GET /account/v1/balance, field balance (USD) vs usd (cents), 5-minute cache and DRY_RUN fallback. Development only: no live balance queries. Trigger keywords: "get_real_balance", "account/v1/balance", "кэш баланса", "DRY_RUN_BALANCE_FALLBACK", "единицы баланса". Описывает код бота; живые запросы к API — только по фразе владельца.'
---
# dmarket_get_account_balance

> Статус: сверено с кодом на HEAD `0a1e46f` (2026-11-30). Истина — код; при расхождении верь коду и сообщи владельцу.

## Где в коде
- Метод клиента `get_real_balance` (класс `_AccountMixin` — `src/api/dmarket_api_client/account.py:45`) — `src/api/dmarket_api_client/account.py:59`
- Эндпоинт `GET /account/v1/balance` (`make_request("GET", "/account/v1/balance")`) — `src/api/dmarket_api_client/account.py:66`
- Если в ответе есть `"usdAvailableToWithdraw"`, оно только логируется как `OBSERVED (not used)` и не возвращается — `src/api/dmarket_api_client/account.py:69`, `src/api/dmarket_api_client/account.py:77`
- Приоритет извлечения баланса: сначала `"balance"` как `float`, иначе `"usd"` через `cents_to_usd` — `src/api/dmarket_api_client/account.py:78`, `src/api/dmarket_api_client/account.py:80`
- Встроенный in-memory кэш с TTL `_BALANCE_CACHE_TTL: float = 300.0` (5 минут) — `src/api/dmarket_api_client/account.py:57`
- При ошибке и отсутствии кэша в режиме `Config.DRY_RUN` возвращается `DRY_RUN_BALANCE_FALLBACK` (`"1000.0"`) — `src/api/dmarket_api_client/account.py:97`

## Единицы цен
- Поле `"balance"` трактуется как доллары (`usd_balance = float(res["balance"])`) — `src/api/dmarket_api_client/account.py:79`
- Поле `"usd"` трактуется как центы и переводится в доллары через `cents_to_usd`: `usd_balance = cents_to_usd(res["usd"])` — `src/api/dmarket_api_client/account.py:81`

## Как использовать
- Использовать офлайн для чтения и проверки логики получения баланса, кэширования и fallback в `DRY_RUN`.
- Скрипты, импортирующие код бота, запускать с `DMARKET_DATA_DIR` во временной папке до импортов и флагами `python -I -B`.
- Учитывать пер-эндпоинтные лимиты `EndpointRateLimiter` — `src/api/dmarket_api_client/rate_limiter.py:80`

## Безопасность (обязательно)
- Не выполнять запрос к API DMarket самостоятельно. Живое чтение — только после фразы владельца «разрешаю: запрос к API DMarket <эндпоинт> (только чтение, лимит N)».
- `.env` не читать (использовать только `.env.example`).

## Справка: спецификация (не код)
- Эндпоинт баланса в спецификации: `GET /account/v1/balance` — `.agents/skills/dmarket-api-reference/references/account.md:11`

## Ранее
- Прежняя версия навыка указывала поле `dmc` в ответе и не описывала различие единиц между `balance` (USD) и `usd` (центы), а также то, что `usdAvailableToWithdraw` только логируется.

## Не проверено
- Актуальный набор полей ответа живого `GET /account/v1/balance` на текущем аккаунте (живой запрос не выполнялся).
