---
name: rate_limit_analyzer
description: 'Use when writing, reviewing or testing bot code that handles API rate limiting or backoff: EndpointRateLimiter, ENDPOINT_LIMITS, SAFETY_MARGIN, record_429, CircuitBreaker, should_trip. Development only: no live API requests. Trigger keywords: "EndpointRateLimiter", "rate_limiter.py", "backoff.py", "CircuitBreaker", "record_429", "SAFETY_MARGIN". Описывает код бота; живые запросы к API — только по фразе владельца.'
---
# rate_limit_analyzer

> Статус: сверено с кодом на HEAD `818222a` (2026-11-30). Истина — код; при расхождении верь коду и сообщи владельцу.

## Где в коде
- Пер-эндпоинтный лимитер `EndpointRateLimiter` (на базе `TokenBucket`, строка `src/api/dmarket_api_client/rate_limiter.py:31`) — `src/api/dmarket_api_client/rate_limiter.py:80`
- Таблица лимитов `ENDPOINT_LIMITS` (`offers`: 10.0, `aggregated-prices`: 10.0, `customized-fees`: 6.0, `last-sales`: 6.0, `fee`: 110.0, `DEFAULT_LIMIT` = 20.0) — `src/api/dmarket_api_client/rate_limiter.py:90-99`
- Запас безопасности `SAFETY_MARGIN = 0.5` (адаптивно от `ADAPTIVE_MARGIN_MIN = 0.3` до `ADAPTIVE_MARGIN_MAX = 0.7`) — `src/api/dmarket_api_client/rate_limiter.py:100-102`
- Учёт 429 в скользящем окне `record_429` и адаптация `_adapt_safety_margin` — `src/api/dmarket_api_client/rate_limiter.py:138`, `src/api/dmarket_api_client/rate_limiter.py:172`
- Дублирующая таблица `ENDPOINT_RATE_LIMITS` в клиенте `DMarketAPIClient` (также `_semaphore`, `_backoff_delay`) — `src/api/dmarket_api_client/core.py:146-153`
- Предохранитель и джиттер: `CircuitBreaker`, `should_trip` (429 и >=500 кроме `503`), `extract_backoff_from_headers` — `src/api/dmarket_api_client/backoff.py:43`, `src/api/dmarket_api_client/backoff.py:272`, `src/api/dmarket_api_client/backoff.py:292`

## Тесты
- Юнит-тесты `TestTokenBucket` и `TestEndpointRateLimiter` — `tests/unit/test_api_client.py:11`, `tests/unit/test_api_client.py:33`
- Проверка `EndpointRateLimiter` для эндпоинта комиссий — `tests/unit/test_f12_fee_schedule.py:139`
- Тесты `TestBackoffExtended` — `tests/unit/test_db_risk_extended.py:247`
- Тесты ожидания при 429 (`DMarketAPIClient`) — `tests/unit/test_retry_wait_429.py:12`

## Как использовать
- Использовать офлайн при изменении лимитов, ключей путей в `ENDPOINT_LIMITS` или логики `CircuitBreaker`.
- Следить за совпадением ключей путей в `rate_limiter.py` и `core.py` (см. `src/api/dmarket_api_client/AGENTS.md:18`).
- Скрипты, импортирующие код бота, запускать с `DMARKET_DATA_DIR` во временной папке до импортов и флагами `python -I -B`.

## Безопасность (обязательно)
- Не выполнять запрос к API DMarket самостоятельно. Живое чтение — только после фразы владельца «разрешаю: запрос к API DMarket <эндпоинт> (только чтение, лимит N)».
- Запись на сервер не выполнять никогда; `DRY_RUN=true` не снимать.
- `.env` не читать (использовать только `.env.example`).

## Справка: спецификация (не код)
- Сводка лимитов `ENDPOINT_LIMITS` по эндпоинтам (не плоские 10 req/s) — `.agents/skills/dmarket-api-reference/references/rate-limits.md:6-15`

## Ранее
- Прежняя версия навыка состояла из 11 строк общих слов без ссылок на `EndpointRateLimiter`, `core.py` и `backoff.py`.

## Не проверено
- Фактическая частота ответов HTTP 429 на живом аккаунте (сетевые запросы не выполнялись).
