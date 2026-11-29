# Analytics Subsystem — Subsystem Knowledge

## Назначение
`src/analytics/` — оценка событий, самоанализ спреда, надбавки за наклейки/филлеры и фасады к `backtester/` и `price_analytics/`.

## Ключевые файлы
- `src/analytics/event_calendar.py:95` (`EventCalendar`)
- `src/analytics/self_reflection.py:64` (`SelfReflectionEngine`), `:250` (адаптация `MIN_SPREAD_PCT`)
- `src/analytics/stickers_evaluator.py:229` (`StickerEvaluator`)
- `src/analytics/filler_tracker.py:66` (`is_filler`), `:71` (`get_filler_multiplier`)
- Фасады: `src/analytics/backtester.py`, `src/analytics/price_analytics.py`

## Инварианты
- Доступ к `price_db` — только на чтение (исключение: кэши в `event_calendar.py:259` и `self_reflection.py`).
- Использовать только данные DMarket (`cb70b75`).

## Недавние изменения
- `cb70b75` (2026-11-25): обновлены комментарии в `src/analytics/stickers_evaluator.py` под DMarket-only (`2b8dcc0`).
- `1055ff9` (2026-08-02): **Ранее:** `rare_valuation.py` → удалено из рабочего контура (`src/_archived/`) без замены; дубликат `pricing.py`.

## Открытые задачи
- **B6:** `src/analytics/self_reflection.py:250,279` — адаптивная поправка `MIN_SPREAD_PCT` (используется в `scheduler.py:181-188` без жёсткого ограничителя).

## Тесты
- `tests/unit/test_stickers_evaluator_v15_4.py`, `tests/test_price_history_and_event_shield.py`.

Последнее обновление: 2026-11-29 (HEAD 913346c)
