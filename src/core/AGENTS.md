# Core Subsystem — Subsystem Knowledge

## Назначение
`src/core/` — жизненный цикл демона, автономный сканер, пайплайн перепродажи, shadow-движок и контекстная аналитика; основная торговая логика снайпинга вынесена в `src/core/target_sniping/`.

## Ключевые файлы
- Lifecycle: `src/core/application.py:15` (`Application`), `app_initialization.py:8`, `app_lifecycle.py:8`, `app_recovery.py:8`, `app_signals.py:10`, `app_notifications.py:8`
- Сканер и перепродажа: `src/core/autonomous_scanner.py:113` (`run_autonomous_scanner`), `resale_pipeline.py:31` (`ResalePipeline`)
- Shadow/инфраструктура: `shadow_engine.py:80` (`ShadowEngine`), `live_shadow.py:60` (`LiveShadow`), `event_shield.py:20`, `item_intel.py:77`, `daily_briefing.py:46`, `sandbox_scenarios.py:12`

## Инварианты
- Правки в `app_lifecycle.py` и `autonomous_scanner.py` требуют особой осторожности и явного `Proceed` перед коммитом.
- `DRY_RUN=True` по умолчанию (`src/config.py:236`); `ResalePipeline.sell_inventory_items()` пропускает `exclusive`-позиции (`3b9ed83`).
- Торговые формулы и пороги снайпинга не дублировать сюда — они живут в `src/core/target_sniping/`.

## Недавние изменения
- `3b9ed83` (2026-11-27): `resale_pipeline.py` пропускает `exclusive` в `/sell`.
- **Ранее:** `get_waxpeer_api` в `app_initialization.py` → удалено без замены в `cb70b75` (2026-11-25) как остаток внешних площадок.

## Открытые задачи
- **B4-rest:** синхронные вызовы `price_db` в `src/core/item_intel.py:100,311-313`.
- **B14:** блокирующие вызовы `os.path.join` / `os.path.isfile` в `src/core/autonomous_scanner.py:149-152`.

## Тесты
- `tests/core/test_application_lifecycle.py`, `tests/core/test_core_initialization.py`, `tests/unit/test_autonomous_scanner.py`, `tests/unit/test_resale_pipeline.py`, `tests/unit/test_sel3_sell_paths.py`, `tests/unit/test_shadow_engine.py`.

Последнее обновление: 2026-11-29 (HEAD 913346c)
