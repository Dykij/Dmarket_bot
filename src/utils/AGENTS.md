# src/utils/

## Назначение
Общие утилиты бота: конвертация денежных единиц, расчёт комиссий (статика и observe-only парсер `customized-fees`), конфиг-вотчер, health-сервер, синхронизация часов, профиль запросов и хранилище секретов.

## Ключевые файлы
- `src/utils/units.py:cents_to_usd` (строка 11), `usd_to_cents` (строка 16): единый конвертер центов DMarket в USD.
- `src/utils/fee_utils.py:VERIFIED_DMARKET_FEE_RATE` (строка 28), `get_sell_fee_rate` (строка 31), `get_total_fee_rate` (строка 77): ставка 5% для расчёта комиссий.
- `src/utils/fee_schedule.py:FeeSchedule` (строка 20), `parse_customized_fees` (строка 48): observe-only расписание комиссий из `/exchange/v1/customized-fees`.
- `src/utils/config_watcher.py:ConfigWatcher` (строка 27): горячая перезагрузка конфигурации с синхронизацией `os.environ`.
- `src/utils/clock_sync.py:ClockSync` (строка 31), `data_dir.py:get_data_dir` (строка 6), `decimal_helpers.py` (5), `exceptions.py` (35), `database.py` (18), `health_server.py` (85), `logging_setup.py` (100), `query_profiler.py` (58), `charts.py` (33), `vault.py` (17), `vault_client.py` (7).

## Инварианты
- Денежная математика должна использовать `cents_to_usd`/`usd_to_cents` (`units.py`) и `Decimal`, избегая дрейфа `float`.
- Торговые решения сейчас используют `VERIFIED_DMARKET_FEE_RATE = 0.05` (`fee_utils.py:28`, `src/config.py:42`); не подключать `fee_schedule.py` в торговые решения без полного бэктеста (`26f4843`).

## Недавние изменения
- `26f4843` (2026-11-28): добавлен `src/utils/fee_schedule.py` в observe-only режиме (`FeeSchedule`, `parse_customized_fees`).
- `51f41a7` (2026-11-24): добавлен `src/utils/units.py` (`cents_to_usd`, `usd_to_cents`).
- `d635024` (2026-09-22): `config_watcher.py` синхронизирует `os.environ` при reload.

## Открытые задачи
- **B11–B13**: `src/utils/fee_utils.py:28-74` — захардкоженная ставка `VERIFIED_DMARKET_FEE_RATE = 0.05` не верифицирована по актуальной документации DMarket; `fee_schedule.py` ещё не связан с принятием торговых решений.

## Тесты
- `tests/unit/test_f12_fee_schedule.py`
- `tests/unit/test_units.py`
- `tests/unit/test_fee_utils.py`
- `tests/unit/test_config_watcher.py`
- `tests/utils/test_http_health_endpoints.py`

Последнее обновление: 2026-11-29 (HEAD 913346c)
