---
name: scan
description: 'Use when writing, reviewing or testing bot code that inspects already-collected offline SQLite or CSV market snapshots: PriceHistoryDB, dmarket_state.db, dmarket_history.db, obi_collector.py, mode=ro. Development only: no live API or predictive checks. Trigger keywords: "obi_collector.py", "dmarket_state.db", "dmarket_history.db", "decision_logs", "mode=ro", "snap_". Описывает код бота; живые запросы к API — только по фразе владельца.'
---
# scan

> Статус: сверено с кодом на HEAD `818222a` (2026-11-30). Истина — код; при расхождении верь коду и сообщи владельцу.

## Где в коде
- Локальные БД в `data/`: `state_db: str = "dmarket_state.db"` и `history_db: str = "dmarket_history.db"` в `PriceHistoryDB` — `src/db/price_history/core.py:68-69`
- Основные таблицы SQLite: `decision_logs` (`src/db/price_history/core.py:340`), `price_history` (`src/db/price_history/core.py:472`), `trade_history` (`src/db/price_history/core.py:499`)
- Сборщик снимков стакана `obi_collector.py`: пишет `snap_<TAG>.csv` (`SNAP_HEADER` на `src/collector/obi_collector.py:39`: `tick_ts, recv_ts, name, best_ask, best_bid, ask_count, bid_count`), `ticks_<TAG>.csv` (`src/collector/obi_collector.py:140`) и `run_<TAG>.json` в `--out-dir` (по умолчанию `dmarket_audits/collect`) — `src/collector/obi_collector.py:39`, `src/collector/obi_collector.py:139-140`, `src/collector/obi_collector.py:448`
- Читатели БД в коде: `obi_regression.py` (`get_data_dir() / "dmarket_state.db"`) и `scheduler.py` (`db_files`) — `src/analysis/backtest/obi_regression.py:30`, `src/core/target_sniping/scheduler.py:318`

## Тесты
- Юнит-тесты и селфтест сборщика `obi_collector` — `tests/unit/test_obi_collector.py:1`

## Как использовать
- Для отладки кода открывать уже собранные локальные БД строго только на чтение: `sqlite3.connect("file:<path>?mode=ro", uri=True)` (см. `.agents/skills/backtest-validation/SKILL.md:17`).
- Допустимы только описательные проверки собранных данных: число строк, наличие полей, доля инверсий `best_ask < best_bid` (`ask < bid`).
- Скрипты, импортирующие код бота, запускать с `DMARKET_DATA_DIR` во временной папке до импортов и флагами `python -I -B`; после запуска проверить `git status` и `ls -ld data` (ожидается `dr-xr-xr-x`).

## Безопасность (обязательно)
- Никаких запросов к API DMarket самостоятельно. Живое чтение — только после фразы владельца «разрешаю: запрос к API DMarket <эндпоинт> (только чтение, лимит N)».
- Никаких предиктивных проверок связи `OBI/OFI` → доходность на тестовых данных до финального анализа (правило «не подглядывать»).
- Не писать в `data/`; открывать БД только с `mode=ro`.
- Запись на сервер не выполнять никогда; `DRY_RUN=true` не снимать; `.env` не читать (только `.env.example`).

## Справка: карта данных (не код)
- Описание таблиц `decision_logs`, `price_history`, `trade_history` и запрет подглядывания — `.agents/skills/backtest-validation/SKILL.md:10-17`

## Ранее
- Прежняя версия навыка описывала `/scan` через несуществующий инструмент `dmarket_api_items` (0 вхождений в `src/`, HEAD `818222a`) и живые запросы к рынку.

## Не проверено
- Текущее число строк и актуальное содержимое файлов в `data/` (открытие БД в рамках этой задачи запрещено).
