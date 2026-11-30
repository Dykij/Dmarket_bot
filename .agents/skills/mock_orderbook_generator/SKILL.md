---
name: mock_orderbook_generator
description: 'Use when writing, reviewing or testing bot code that uses mock DMarket API payloads and test fixtures: MockBalance, MockItem, MockTarget, create_mock_item, create_mock_items_list, mock_balance_response, mock_item_response. Development only: no live API or trading actions. Trigger keywords: "mock_responses.py", "conftest.py", "MockItem", "create_mock_item", "mock_item_response", "mock_target_response". Описывает код бота; живые запросы к API — только по фразе владельца.'
---
# mock_orderbook_generator

> Статус: сверено с кодом на HEAD `818222a` (2026-11-30). Истина — код; при расхождении верь коду и сообщи владельцу.

## Где в коде
- Фабрики и датаклассы моков в `tests/fixtures/mock_responses.py`: `MockBalance` (`tests/fixtures/mock_responses.py:40`), `create_mock_balance_response` (`tests/fixtures/mock_responses.py:75`), `MockItem` (`tests/fixtures/mock_responses.py:97`), `create_mock_item` (`tests/fixtures/mock_responses.py:168`), `create_mock_items_list` (`tests/fixtures/mock_responses.py:214`), `MockTarget` (`tests/fixtures/mock_responses.py:255`), `create_mock_target` (`tests/fixtures/mock_responses.py:277`) — `tests/fixtures/mock_responses.py:40`, `tests/fixtures/mock_responses.py:97`, `tests/fixtures/mock_responses.py:168`, `tests/fixtures/mock_responses.py:214`, `tests/fixtures/mock_responses.py:255`, `tests/fixtures/mock_responses.py:277`
- Pytest-фикстуры в `tests/conftest.py`: `mock_balance_response` (`tests/conftest.py:654`), `mock_item_response` (`tests/conftest.py:673`), `mock_items_list_response` (`tests/conftest.py:695`), `mock_target_response` (`tests/conftest.py:720`) — `tests/conftest.py:654`, `tests/conftest.py:673`, `tests/conftest.py:695`, `tests/conftest.py:720`
- Фикстура арбитражных данных `mock_arbitrage_data` — `tests/fixtures/common_fixtures.py:62`

## Тесты
- Модули `tests/fixtures/mock_responses.py`, `tests/fixtures/common_fixtures.py` и `tests/conftest.py` являются базовой инфраструктурой юнит-тестов проекта.

## Единицы цен
- В `MockBalance`, `MockItem` и `MockTarget` цены задаются в центах (`usd_cents`, `price_cents`, `suggested_price_cents`), с методами перевода `to_usd()` / `to_price_usd()` (`/ 100`) — `tests/fixtures/mock_responses.py:46`, `tests/fixtures/mock_responses.py:105`, `tests/fixtures/mock_responses.py:133`

## Как использовать
- Использовать существующие фабрики из `tests/fixtures/mock_responses.py` и фикстуры из `tests/conftest.py` вместо создания дублирующих генераторов.
- Учитывать, что `DMARKET_COMMISSION = 0.07` в `tests/fixtures/mock_responses.py:28` отличается от `FEE_RATE` = `0.05` (`src/config.py:42`).
- Скрипты, импортирующие код бота, запускать с `DMARKET_DATA_DIR` во временной папке до импортов и флагами `python -I -B`.

## Безопасность (обязательно)
- Не выполнять запрос к API DMarket самостоятельно. Живое чтение — только после фразы владельца «разрешаю: запрос к API DMarket <эндпоинт> (только чтение, лимит N)».
- Запись на сервер не выполнять никогда; `DRY_RUN=true` не снимать.
- `.env` не читать (использовать только `.env.example`).

## Ранее
- Прежняя версия навыка описывала вымышленный генератор синтетического стакана (с флоатом, паттерном и трейд-локом) без ссылок на `tests/fixtures/mock_responses.py` и `tests/conftest.py`.

## Не проверено
- Полное соответствие всех полей `MockItem`/`MockTarget` формату ответов DMarket Trading API v2.0.0 без живого запроса.
