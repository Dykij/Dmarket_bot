---
name: dmarket_get_user_targets
description: 'Use when writing, reviewing or testing bot code that reads the target list: _TargetsMixin.get_user_targets, GET /marketplace-api/v1/user-targets, gameId/limit/cursor params. Development only: no live account queries; the method has no callers in src/. Trigger keywords: "get_user_targets", "user-targets", "пагинация таргетов", "тест get_user_targets". Описывает код бота; живые запросы к API — только по фразе владельца.'
---
# dmarket_get_user_targets

> Статус: сверено с кодом на HEAD `0a1e46f` (2026-11-30). Истина — код; при расхождении верь коду и сообщи владельцу.

## Где в коде
- Метод клиента `get_user_targets` (класс `_TargetsMixin` — `src/api/dmarket_api_client/targets.py:16`) — `src/api/dmarket_api_client/targets.py:83`
- Эндпоинт `GET /marketplace-api/v1/user-targets` (`"/marketplace-api/v1/user-targets"`) — `src/api/dmarket_api_client/targets.py:93`
- Обязательные query-параметры `params = {"gameId": game_id, "limit": limit}` (по умолчанию `limit: int = 50`) — `src/api/dmarket_api_client/targets.py:89`
- Опциональный параметр пагинации `params["cursor"] = cursor` — `src/api/dmarket_api_client/targets.py:91`
- В `src/` метод не вызывается; контракт проверен в юнит-тесте `test_get_user_targets` — `tests/unit/test_targets.py:24`

## Единицы цен
- В `get_user_targets` ответ возвращается как сырой `dict` без конвертации цен (`make_request`) — `src/api/dmarket_api_client/targets.py:92`
- Для перевода центов в доллары в проекте используется `cents_to_usd` — `src/utils/units.py:11`

## Как использовать
- Использовать офлайн для чтения и проверки кода/тестов, работающих с `get_user_targets`.
- Скрипты, импортирующие код бота, запускать с `DMARKET_DATA_DIR` во временной папке до импортов и флагами `python -I -B`.
- Учитывать пер-эндпоинтные лимиты `EndpointRateLimiter` — `src/api/dmarket_api_client/rate_limiter.py:80`

## Безопасность (обязательно)
- Не выполнять запрос к API DMarket самостоятельно. Живое чтение — только после фразы владельца «разрешаю: запрос к API DMarket <эндпоинт> (только чтение, лимит N)».
- `.env` не читать (использовать только `.env.example`).

## Справка: спецификация (не код)
- Чтение активных таргетов в справочнике навыка: `GET /marketplace-api/v1/user-targets` — `.agents/skills/dmarket-api-reference/references/targets.md:15`
- В самой спецификации (спецификация v2.0.0, docs.dmarket.com/v1/swagger.html, проверено 2026-11-30) пути `GET /marketplace-api/v1/user-targets` нет; список таргетов — `GET /marketplace-api/v2/user/targets`, цены — целые центы. Код (`src/api/dmarket_api_client/targets.py:93`) вызывает v1 — расхождение записано в список рефакторинга.

## Ранее
- Прежняя версия навыка указывала `targetId`; в коде `targetId` не встречается (grep -w по src/, HEAD 0a1e46f).
- Прежняя версия навыка также указывала входные параметры `title` и `treeFilters`, которых нет в сигнатуре `get_user_targets` (`src/api/dmarket_api_client/targets.py:84`).

## Не проверено
- Реальная структура JSON-ответа сервера DMarket для `/marketplace-api/v1/user-targets` (живой запрос не выполнялся, вызовов в `src/` нет).
