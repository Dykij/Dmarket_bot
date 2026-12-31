# База данных бота: схема, миграции, бэкапы

Дата: 2026-12-22. Ветка: `test/intramarket-audit` + серия патчей `db-hardening`.

## Файлы

| Файл | Кто открывает | Что внутри |
|---|---|---|
| `dmarket_state.db` | `PriceHistoryDB` (`src/db/price_history/core.py`) | `virtual_inventory`, `scanning_state`, `active_targets`, `missed_opportunities`, `decision_logs`, `asset_status`, `low_fee_cache`, `pump_blacklist`, `equity_snapshots`, `risk_events`, `buy_intents`, `schema_version` |
| `dmarket_history.db` | `PriceHistoryDB` | `price_history`, `trade_history`, `schema_version` |
| `dmarket_trading.db` | `ProfitTrackerDB` (`src/db/profit_tracker.py`, глобальный `db`) | `trades`, `daily_pnl`, `open_positions` |
| `dmarket_shadow.db` | `ShadowEngine` (`src/core/shadow_engine.py`) | `shadow_inventory`, `shadow_snapshots`, `shadow_strategies` |

Расположение: переменная `DMARKET_DATA_DIR`, иначе `<корень>/data`. Резервные копии: `DMARKET_BACKUP_DIR`, иначе `<данные>/backups`.

## Миграции

- Каждая БД применяет свои шаги в одной транзакции `BEGIN IMMEDIATE`. Ошибка или обрыв посреди миграции откатывает всё, следующий старт повторяет её целиком.
- Версии пишутся в `schema_version`: state = 5 (3 — `virtual_inventory.simulated`: покупка сделана в DRY_RUN; 4 — таблица `buy_intents`: покупка записана до запроса; 5 — `virtual_inventory.offer_attr_id`: связь по id оффера), history = 4 (см. константы в `schema.py`).
- Перед миграцией существующей БД с данными автоматически делается проверенная копия `*-pre-migration-*.db` (хранятся последние 3).
- Миграции только добавляют колонки и индексы. Строки не удаляются и не пересчитываются.
- Дубликаты в `trade_history` при старте НЕ удаляются. Если они мешают уникальному индексу, индекс пропускается, в лог пишется число групп дубликатов, а `save_trades_batch` вставляет только строки, которых ещё нет.

## Старт

- `PRAGMA quick_check` обеих баз до миграций. Повреждённая база останавливает старт, файл не меняется и не чинится. На 1,85 млн строк истории проверка заняла 2,4 с (не на Deck).
- Нужна миграция, а копию записать нельзя: старт останавливается до миграции, в ошибке указано `export DMARKET_BACKUP_DIR=...`. Миграция не нужна: копия не делается и старту не мешает.
- Папка данных `r-xr-xr-x`: SQLite работает, только если файлы `-wal` и `-shm` уже лежат рядом с базой. Иначе старт падает, как и раньше, но с объяснением.
- `price_db` открывается при импорте `src.db.price_history`, поэтому `DMARKET_DATA_DIR` и `DMARKET_BACKUP_DIR` задавать в окружении до запуска, а не в `.env`.

## Копии

- `PriceHistoryDB.backup()` (`src/db/backup.py`): trading, state и history через backup API. Перед копией проверяется место, после копии `integrity_check`, затем файл получает итоговое имя. `_db_lock` не удерживается.
- Планировщик вызывает её каждые 8 часов, новая копия делается не чаще раза в 20 часов. Хранится 3 state, 3 history, 7 trading. Сбой одной базы не мешает другим и пишется в лог как ERROR.
- Ротация удаляет только файлы, имя которых полностью совпало с `<база>-<метка>-<время>.db`.
- `dmarket_shadow.db` не копируется.
- Восстановление при остановленном боте: `backup.restore(копия, база)`. Новый файл сначала пишется и проверяется рядом, потом живой файл и его `-wal`/`-shm` переносятся в `*.replaced-<время>`.

## Тесты

- `tests/db/test_db_hardening.py`: старт без удаления дубликатов, работа `save_trades_batch` без индекса, `schema_version`, откат миграции при сбое, копия до миграции, идемпотентный `close`, параллельные записи в `PriceHistoryDB` и `ProfitTrackerDB`, `backup()`.
- `tests/db/test_sqlite_backup.py`: копия под живой записью, ротация, восстановление, отказ на повреждённом файле.
- `tests/db/test_db_failure_modes.py`: папка только для чтения, повреждённая страница, нет места при копии и при записи, `kill -9` посреди записи, два процесса, занятая база.
- `tests/db/test_backup_space_and_sidecars.py`: нет лишних файлов, база сделок, место, частота, независимость копий, сбой восстановления.
- `tests/db/test_sqlite_retry_decorator.py`: писатель использует своё соединение (раньше общее, что давало предупреждение «cannot commit»).

## Известные ограничения

- `cleanup_old_trades` (90 дней) и `cleanup_old_prices` (30 дней) удаляют старые строки каждые 8 часов. Это существующая политика хранения, она не менялась; решение по старым строкам Богдана.
- Соединения `ShadowEngine` и `ProfitTrackerDB` не проходят через `_db_lock` `PriceHistoryDB`; `ProfitTrackerDB` защищён своим замком.
