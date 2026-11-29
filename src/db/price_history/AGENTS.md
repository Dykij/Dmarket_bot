# src/db/price_history/

## Назначение
SQLite-хранилище состояния бота (`dmarket_state.db` OLTP) и ценовой истории (`dmarket_history.db` OLAP) в режиме WAL через `PriceHistoryDB` и выделенный `ThreadPoolExecutor`.

## Ключевые файлы
- `src/db/price_history/core.py:PriceHistoryDB` (строки 51, 54, 83, 90): инициализация, пул `_db_executor`, `state_conn` и `history_conn`.
- `src/db/price_history/__init__.py`: экспортирует синглтон `price_db`.
- `src/db/price_history/inventory.py:_InventoryMixin` (строка 28): виртуальный инвентарь и позиции.
- `src/db/price_history/asset_status.py:_AssetStatusMixin` (строки 21, 28, 59, 75, 82): `update_asset_status`, `get_asset_status`, `mark_reverted`, `is_known_item`.
- `src/db/price_history/state.py:_StateMixin` (строка 21), `targets.py:_TargetsMixin` (строка 22), `history.py:_HistoryMixin` (строка 22).
- `src/db/price_history/analytics_logs.py:_AnalyticsLogsMixin` (строка 19), `low_fee.py:_LowFeeMixin` (строка 18), `pump_blacklist.py:_PumpBlacklistMixin` (строка 38).
- Связанные модули `src/db/`: `src/db/sqlite_helpers.py:apply_sqlite_pragmas` (строка 3), `src/db/db_retry.py:with_db_retry` (строка 64), `src/db/profit_tracker.py:ProfitTrackerDB` (строка 13, `dmarket_trading.db`).

## Инварианты
- Используется только `sqlite3` (WAL + `apply_sqlite_pragmas`), PostgreSQL/`asyncpg`/`aiosqlite` не применяются.
- Запись и чтение идут через `PriceHistoryDB` и `_db_executor`, не вызывать долгие запросы прямо в event loop без обёртки.
- `get_virtual_inventory` возвращает `dict` (контракт с вызывающим кодом в `control_bot`), не сырой `sqlite3.Row`.

## Недавние изменения
- `5b34914` (2026-11-27): добавлен выбор колонок `strategy` и `exclusive` в `get_virtual_inventory`.
- `f0fd199` (2026-11-26): `get_virtual_inventory` переведён с `sqlite3.Row` на `dict`.
- `7df3dcf` (2026-09-15): Ранее: 27 мёртвых методов в `src/db/price_history/history.py` и соседних миксинах → удалены, PRAGMA вынесены в `src/db/sqlite_helpers.py`.

## Открытые задачи
- **B3-rest**: в `src/db/price_history/core.py:83,90` и `src/db/profit_tracker.py:22` всё ещё выставляется `row_factory = sqlite3.Row`.
- **N4**: в `src/db/price_history/asset_status.py:28-87` отсутствует ретеншн/очистка устаревших записей `asset_status`.

## Тесты
- `tests/unit/test_row_dict_contract.py`
- `tests/unit/test_price_history_db.py`
- `tests/test_sqlite_basic_operations.py`
- `tests/db/test_sqlite_retry_decorator.py`

Последнее обновление: 2026-11-29 (HEAD 913346c)
