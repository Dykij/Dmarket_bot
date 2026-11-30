---
name: dmarket_remove_targets
description: 'Use when writing, reviewing or testing bot code that deletes targets: _TargetsMixin.batch_delete_targets, POST /marketplace-api/v1/user-targets/delete. Development only: never cancels real targets; the method has no callers in src/. Trigger keywords: "batch_delete_targets", "user-targets/delete", "удаление таргетов в коде", "тест batch_delete_targets". Описывает код бота; живые запросы к API — только по фразе владельца.'
---
# dmarket_remove_targets

> Статус: сверено с кодом на HEAD `0a1e46f` (2026-11-30). Истина — код; при расхождении верь коду и сообщи владельцу.

## Где в коде
- Метод клиента `batch_delete_targets` (класс `_TargetsMixin` — `src/api/dmarket_api_client/targets.py:16`) — `src/api/dmarket_api_client/targets.py:46`
- Эндпоинт `"/marketplace-api/v1/user-targets/delete"` (метод `"POST"`) — `src/api/dmarket_api_client/targets.py:52`
- Тело запроса `body={"Targets": targets}` — `src/api/dmarket_api_client/targets.py:53`
- Операция классифицируется как мутация в `_is_mutation` — `src/api/dmarket_api_client/core.py:108`
- Повтор мутаций только через `_retry_if_not_processed` (HTTP 429 или ошибка соединения) — `src/api/dmarket_api_client/core.py:115`
- Симуляция в режиме `Config.DRY_RUN` (`DRY_RUN: bool = True`) — `src/api/dmarket_api_client/core.py:369`, `src/config.py:236`
- В `src/` метод `batch_delete_targets` не вызывается (git grep -w по src/ без пакета клиента, HEAD 0a1e46f).

## Единицы цен
- Эндпоинт удаления таргетов в `batch_delete_targets` ценовые поля не конвертирует — `src/api/dmarket_api_client/targets.py:46`

## Как использовать
- Использовать офлайн для проверки логики отмены/удаления таргетов в коде и тестах.
- Скрипты, импортирующие код бота, запускать с `DMARKET_DATA_DIR` во временной папке до импортов и флагами `python -I -B`.
- Учитывать пер-эндпоинтные лимиты `EndpointRateLimiter` — `src/api/dmarket_api_client/rate_limiter.py:80`

## Безопасность (обязательно)
- Не выполнять запрос к API DMarket самостоятельно. Живое чтение — только после фразы владельца «разрешаю: запрос к API DMarket <эндпоинт> (только чтение, лимит N)».
- Запись на сервер в рамках навыка не выполнять никогда. DRY_RUN=true не снимать.
- `.env` не читать (использовать только `.env.example`).

## Справка: спецификация (не код)
- Отмена активного таргета в спецификации: `POST /marketplace-api/v1/user-targets/delete` (не `/close`) — `.agents/skills/dmarket-api-reference/references/targets.md:11`

## Ранее
- Прежняя версия навыка не содержала ссылок на `batch_delete_targets`, `_is_mutation`, `DRY_RUN` и запрета живых запросов.

## Не проверено
- Точные ключи элементов списка `targets` на сервере (в `src/` метод `batch_delete_targets` не вызывается).
