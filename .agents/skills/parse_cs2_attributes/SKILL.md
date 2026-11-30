---
name: parse_cs2_attributes
description: 'Use when writing, reviewing or testing bot code that extracts or scores CS2 item attributes: _extract_item_attributes, floatPartValue, paintSeed, phase, treeFilters, FLOAT_FILTER, StickerEvaluator. Development only: no live API or trading actions. Trigger keywords: "_extract_item_attributes", "floatPartValue", "paintSeed", "treeFilters", "FLOAT_FILTER", "StickerEvaluator", "get_item_title". Описывает код бота; живые запросы к API — только по фразе владельца.'
---
# parse_cs2_attributes

> Статус: сверено с кодом на HEAD `818222a` (2026-11-30). Истина — код; при расхождении верь коду и сообщи владельцу.

## Где в коде
- Извлечение атрибутов из JSON: `_extract_item_attributes` разбирает `attributes` (как `list` словарей `{"key": ..., "value": ...}` или `dict`) в `src/core/target_sniping/filter.py:124` и вызывается для `item.get("attributes", [])` в `src/core/target_sniping/filter.py:243`
- Извлечение названия (V1 `title` или V2 `attributes`): `get_item_title` — `src/core/target_sniping/item_utils.py:12`
- Атрибут float `floatPartValue` читается в `_apply_float_date_premium` (`src/core/target_sniping/filter.py:226`), `_calculate_float_premium` (`src/core/target_sniping/pricing.py:147`) и `is_dirty_bs` (`src/core/target_sniping/pricing.py:251`)
- Атрибуты паттерна и фазы `phase` и `paintSeed` читаются в `src/core/target_sniping/filter.py:182` и `_calculate_pattern_premium` (`src/core/target_sniping/pricing.py:187`, `src/core/target_sniping/pricing.py:188`)
- Фильтр `treeFilters` для сканирования редких float/phase: `FLOAT_FILTER = "floatPart=FN-0,FN-1,FN-2,FN-3,MW-0,MW-1"` и `PHASE_FILTERS` — `src/core/target_sniping/scanner.py:311-317`
- Стикеры `item.get("stickers", [])` (`src/core/target_sniping/filter.py:248`) оцениваются через `StickerEvaluator` (`calculate_streak_bonus`, `calculate_combo_premium`) — `src/analytics/stickers_evaluator.py:257`, `src/analytics/stickers_evaluator.py:283`

## Тесты
- Тесты расчёта премий за float (`test_no_float_returns_one`, `test_round_float_05`) и `paintSeed` (`test_normal_paint_seed`) — `tests/unit/test_pricing.py:10`, `tests/unit/test_pricing.py:46`, `tests/unit/test_pricing.py:92`
- Тесты применения премий за float в фильтре (`test_float_premium_applied`, `test_float_date_applied`) — `tests/unit/test_filter.py:443`, `tests/unit/test_filter.py:687`
- Тесты кэша и оценки стикеров (`test_empty_stickers`, `StickerEvaluator`) — `tests/unit/test_sticker_cache.py:10`, `tests/unit/test_stickers_evaluator_v15_4.py:12`

## Как использовать
- Использовать офлайн при доработке парсинга `attributes` (list/dict), `treeFilters` и оценки редкости (`pricing.py`, `stickers_evaluator.py`).
- Скрипты, импортирующие код бота, запускать с `DMARKET_DATA_DIR` во временной папке до импортов и флагами `python -I -B`.

## Безопасность (обязательно)
- Не выполнять запрос к API DMarket самостоятельно. Живое чтение — только после фразы владельца «разрешаю: запрос к API DMarket <эндпоинт> (только чтение, лимит N)».
- Запись на сервер не выполнять никогда; `DRY_RUN=true` не снимать.
- `.env` не читать (использовать только `.env.example`).

## Ранее
- Прежняя версия навыка не содержала ссылок на `_extract_item_attributes`, `floatPartValue`, `paintSeed`, `treeFilters` и `StickerEvaluator`.

## Не проверено
- Появление новых ключей в `attributes` живых ответов DMarket без сетевого запроса.
