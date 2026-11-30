---
name: validate_target_payload
description: 'Use when writing, reviewing or testing bot code that builds target payloads or float filters offline: Targets without clientOrderId, treeFilters floatPart=..., attribute floatPartValue. Development only. Trigger keywords: "валидация payload", "treeFilters", "floatPart", "floatPartValue", "validate target payload". Описывает код бота; живые запросы к API — только по фразе владельца.'
---
# validate_target_payload

> Статус: сверено с кодом на HEAD `0a1e46f` (2026-11-30). Истина — код; при расхождении верь коду и сообщи владельцу.

## Где в коде
- В клиенте `batch_create_targets` принудительно удаляет ключ `clientOrderId` (`t_copy.pop("clientOrderId", None)`) и оборачивает в `Targets` — `src/api/dmarket_api_client/targets.py:38`, `src/api/dmarket_api_client/targets.py:43`
- Фильтрация по float при сканировании рынка передаётся в `treeFilters` строкой `FLOAT_FILTER = "floatPart=FN-0,FN-1,FN-2,FN-3,MW-0,MW-1"` — `src/core/target_sniping/scanner.py:311`
- Передача `treeFilters=FLOAT_FILTER` в `get_market_items_v2` — `src/core/target_sniping/scanner.py:343`
- Атрибут float в распарсенных атрибутах предмета называется `floatPartValue` — `src/core/target_sniping/filter.py:226`, `src/core/target_sniping/pricing.py:147`, `src/core/target_sniping/pricing.py:251`

## Единицы цен
- Код цен не конвертирует (`src/api/dmarket_api_client/targets.py:43`). По спецификации `Price.Amount` — число в долларах («0.5 is 50 cents»), см. «Справка».
- Тест `test_batch_create_targets` передаёт `{"price": {"amount": "100", "currency": "USD"}}` — строчные ключи и строка, не схема спецификации — `tests/unit/test_targets.py:15`
- Перевод долларов в целые центы выполняется через `usd_to_cents` — `src/utils/units.py:16`

## Как использовать
- Проверять офлайн структуру `Targets` (без `clientOrderId`), формат `treeFilters` (`floatPart=...`) и чтение атрибута `floatPartValue`.
- Скрипты, импортирующие код бота, запускать с `DMARKET_DATA_DIR` во временной папке до импортов и флагами `python -I -B`.

## Безопасность (обязательно)
- Не выполнять запрос к API DMarket самостоятельно. Живое чтение — только после фразы владельца «разрешаю: запрос к API DMarket <эндпоинт> (только чтение, лимит N)».
- Запись на сервер в рамках навыка не выполнять никогда. DRY_RUN=true не снимать.
- `.env` не читать (использовать только `.env.example`).

## Справка: спецификация (не код)
- Эндпоинт создания таргетов: `POST /marketplace-api/v1/user-targets/create` — `.agents/skills/dmarket-api-reference/references/targets.md:8`
- Схема элемента `Targets[]` (спецификация v2.0.0, docs.dmarket.com/v1/swagger.html, проверено 2026-11-30): `Amount` (строка, количество), `Price` `{Currency, Amount: число в долларах}`, `Title`, `Attrs` `{paintSeed: целое, phase, floatPartValue}`; в корне обязателен `GameID`.
- Атрибуты таргета задаются в `Attrs` (`floatPartValue` вида `FT-0`, `phase`, `paintSeed`). `treeFilters` выше — фильтр сканирования рынка, к телу таргета он не относится.

## Ранее
- Прежняя версия навыка указывала `float_min`; в коде `float_min` не встречается (grep -w по src/, HEAD 0a1e46f).
- Прежняя версия навыка указывала `float_max`; в коде `float_max` не встречается (grep -w по src/, HEAD 0a1e46f).

## Не проверено
- Реакция живого сервера на тело, отличное от схемы спецификации (запросы не выполнялись).
