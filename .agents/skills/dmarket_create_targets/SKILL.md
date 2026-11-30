---
name: dmarket_create_targets
description: 'Use when writing, reviewing or testing bot code that builds or sends target creation requests: _TargetsMixin.batch_create_targets, POST /marketplace-api/v1/user-targets/create, the Targets payload. Development only: never places real orders; the method has no callers in src/. Trigger keywords: "batch_create_targets", "user-targets/create", "код таргетов", "payload таргета", "тест batch_create_targets". Описывает код бота; живые запросы к API — только по фразе владельца.'
---
# dmarket_create_targets

> Статус: сверено с кодом на HEAD `0a1e46f` (2026-11-30). Истина — код; при расхождении верь коду и сообщи владельцу.

## Где в коде
- Метод клиента `batch_create_targets` (класс `_TargetsMixin` — `src/api/dmarket_api_client/targets.py:16`) — `src/api/dmarket_api_client/targets.py:28`
- Эндпоинт `"/marketplace-api/v1/user-targets/create"` (метод `"POST"`) — `src/api/dmarket_api_client/targets.py:42`
- Тело запроса `body={"Targets": enriched}` — `src/api/dmarket_api_client/targets.py:43`
- Поле `clientOrderId` принудительно удаляется (`t_copy.pop("clientOrderId", None)`) — `src/api/dmarket_api_client/targets.py:38`
- Операция классифицируется как мутация в `_is_mutation` — `src/api/dmarket_api_client/core.py:108`
- Повтор мутаций только через `_retry_if_not_processed` (HTTP 429 или ошибка соединения) — `src/api/dmarket_api_client/core.py:115`
- Симуляция в режиме `Config.DRY_RUN` (по умолчанию `DRY_RUN: bool = True`) — `src/api/dmarket_api_client/core.py:369`, `src/config.py:236`
- В `src/` метод `batch_create_targets` не вызывается; используется в юнит-тесте с `targets` — `tests/unit/test_targets.py:15`

## Единицы цен
- В `batch_create_targets` конвертация цен не выполняется; в юнит-тесте передаётся строка центов `{"amount": "100", "currency": "USD"}` — `tests/unit/test_targets.py:15`
- При переводе USD в центы в боте используется `usd_to_cents` — `src/utils/units.py:16`

## Как использовать
- Использовать офлайн для написания/проверки кода, юнит-тестов и структуры `Targets`.
- Скрипты, импортирующие код бота, запускать с `DMARKET_DATA_DIR` во временной папке до импортов и флагами `python -I -B`.
- Учитывать пер-эндпоинтные лимиты `EndpointRateLimiter` (базовый `DEFAULT_LIMIT` с `SAFETY_MARGIN`), а не плоские 10 req/s — `src/api/dmarket_api_client/rate_limiter.py:80`

## Безопасность (обязательно)
- Не выполнять запрос к API DMarket самостоятельно. Живое чтение — только после фразы владельца «разрешаю: запрос к API DMarket <эндпоинт> (только чтение, лимит N)».
- Запись на сервер в рамках навыка не выполнять никогда. DRY_RUN=true не снимать.
- `.env` не читать (использовать только `.env.example`).

## Справка: спецификация (не код)
- Создание таргетов в спецификации: `POST /marketplace-api/v1/user-targets/create` — `.agents/skills/dmarket-api-reference/references/targets.md:8`

## Ранее
- Прежняя версия навыка указывала `GameID`; в коде `GameID` не встречается (grep -w по src/, HEAD 0a1e46f).
- Прежняя версия навыка не содержала предупреждений о `DRY_RUN` и запрета живых запросов.

## Не проверено
- Серверная схема обязательных ключей внутри элемента массива `Targets` для `/marketplace-api/v1/user-targets/create` (клиент передаёт словари без валидации схемы).
