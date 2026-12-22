# База данных бота: схема, миграции, бэкапы

Дата: 2026-12-22. Ветка: `test/intramarket-audit` + серия патчей `db-hardening`.

## Файлы

| Файл | Кто открывает | Что внутри |
|---|---|---|
| `dmarket_state.db` | `PriceHistoryDB` (`src/db/price_history/core.py`) | `virtual_inventory`, `scanning_state`, `active_targets`, `missed_opportunities`, `decision_logs`, `asset_status`, `low_fee_cache`, `pump_blacklist`, `equity_snapshots`, `risk_events`, `schema_version` |
| `dmarket_history.db` | `PriceHistoryDB` | `price_history`, `trade_history`, `schema_version` |
| `dmarket_trading.db` | `ProfitTrackerDB` (`src/db/profit_tracker.py`, глобальный `db`) | `trades`, `daily_pnl`, `open_positions` |
| `dmarket_shadow.db` | `ShadowEngine` (`src/core/shadow_engine.py`) | `shadow_inventory`, `shadow_snapshots`, `shadow_strategies` |

Расположение: переменная `DMARKET_DATA_DIR`, иначе `<корень>/data`. Резервные копии: `DMARKET_BACKUP_DIR`, иначе `<данные>/backups`.

## Миграции

- Каждая БД применяет свои шаги в одной транзакции `BEGIN IMMEDIATE`. Ошибка или обрыв посреди миграции откатывает всё, следующий старт повторяет её целиком.
- Версии пишутся в `schema_version`: state = 2, history = 4 (см. константы в `schema.py`).
- Перед миграцией существующей БД с данными автоматически делается проверенная копия `*-pre-migration-*.db` (хранятся последние 5).
- Миграции только добавляют колонки и индексы. Строки не удаляются и не пересчитываются.
- Дубликаты в `trade_history` при старте НЕ удаляются. Если они мешают уникальному индексу, индекс пропускается, в лог пишется число групп дубликатов, а `save_trades_batch` вставляет только строки, которых ещё нет.

## Бэкапы

- `PriceHistoryDB.backup()` (`src/db/backup.py`) делает копию через backup API обеих БД. Копия пишется в `*.tmp`, проверяется `PRAGMA integrity_check`, потом получает итоговое имя. Запись не блокирует бота (WAL).
- Планировщик делает копию каждые 8 часов (`scheduler._run_maintenance_loop`), хранится 14 штук на БД.
- Восстановление: `backup.restore(backup_file, target)`. Живой файл и его `-wal`/`-shm` переносятся в `*.replaced-<время>`, ничего не удаляется.
- Старый git-бэкап (push сырых .db в ветку, /tmp, force-push) удалён.

## Тесты

- `tests/db/test_db_hardening.py`: старт без удаления дубликатов, работа `save_trades_batch` без индекса, `schema_version`, откат миграции при сбое, копия до миграции, идемпотентный `close`, параллельные записи в `PriceHistoryDB` и `ProfitTrackerDB`, `backup()`.
- `tests/db/test_sqlite_backup.py`: копия под живой записью, ротация, восстановление, отказ на повреждённом файле.
- `tests/db/test_sqlite_retry_decorator.py`: писатель использует своё соединение (раньше общее, что давало предупреждение «cannot commit»).

## Известные ограничения

- `cleanup_old_trades` (90 дней) и `cleanup_old_prices` (30 дней) удаляют старые строки каждые 8 часов. Это существующая политика хранения, она не менялась; решение по старым строкам Богдана.
- Соединения `ShadowEngine` и `ProfitTrackerDB` не проходят через `_db_lock` `PriceHistoryDB`; `ProfitTrackerDB` защищён своим замком.
- `src/api/health.py: DatabaseHealthCheck` по умолчанию открывает `bot.db` в текущей папке; в рантайме не используется.
