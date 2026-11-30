---
name: market-microstructure-traditional
description: 'Use when writing, reviewing or testing bot code that implements traditional microstructure formulas and estimators: obi.py, volatility.py (Roll, Amihud, Kyle), volume.py (VPIN), hawkes.py, vpin.py. Development only: no live API or trading actions. Trigger keywords: "stoikov_micro_price", "normalized_obi", "kyle_lambda", "amihud_illiquidity", "roll_effective_spread", "HawkesEstimator", "VPINEstimator". Описывает код бота; живые запросы к API — только по фразе владельца.'
---
# market-microstructure-traditional

## Статус
- Статус: **частично** (сверено с кодом на HEAD `a4db07f`).
- Формулы в `src/analysis/microstructure/` (`obi.py`, `volatility.py`, `volume.py`) и `src/analysis/algo_pack/hawkes.py` подключены в цикл бота (см. `market-microstructure`).
- Модуль `src/analysis/algo_pack/vpin.py` (`VPINEstimator`) **не подключён**: `git grep -n "algo_pack.vpin\|from.*vpin import" -- src` показывает 0 импортёров в `src/` (есть только юнит-тесты).

## Где в коде
- `src/analysis/microstructure/obi.py:21` — `stoikov_micro_price` (микро-цена Стойкова).
- `src/analysis/microstructure/obi.py:113` — `normalized_obi` (нормированный дисбаланс стакана).
- `src/analysis/microstructure/obi.py:135` — `ofi` (изменение OBI между наблюдениями).
- `src/analysis/microstructure/obi.py:153` — `obi_z_score` (Z-оценка текущего OBI по истории).
- `src/analysis/microstructure/obi.py:175` — `queue_imbalance` (дисбаланс очередей).
- `src/analysis/microstructure/obi.py:198` — `queue_imbalance_signal` (сигнал по дисбалансу очередей).
- `src/analysis/microstructure/volatility.py:60` — `kyle_lambda` (ценовое влияние объёма).
- `src/analysis/microstructure/volatility.py:90` — `amihud_illiquidity` (коэффициент неликвидности Амихуда).
- `src/analysis/microstructure/volatility.py:204` — `roll_effective_spread` (эффективный спред Ролла, 1984).
- `src/analysis/microstructure/volatility.py:231` — `roll_signal` (сигнал по сравнению спреда Ролла и наблюдаемого спреда).
- `src/analysis/microstructure/volume.py:129` — `compute_vpin` (подключена в `validations.py`).
- `src/analysis/algo_pack/hawkes.py:56` — `HawkesEstimator` (онлайн-оценка интенсивности Хоукса).
- `src/analysis/algo_pack/hawkes.py:245` — `classify_activity_level` (классификация активности по отношению интенсивностей).
- `src/analysis/algo_pack/vpin.py:55` — `VPINEstimator` (в `src/` не подключён).

## Тесты
- `VPINEstimator`: `tests/unit/test_db_risk_extended.py`.
- `compute_vpin`, `check_roll_spread`: `tests/unit/test_validations.py`.
- `normalized_obi`: `tests/unit/test_demand_strategy_v17.py`
- `ofi`: `tests/unit/test_demand_strategy_v17.py`, `tests/unit/test_obi_ofi_pipeline.py`

## Единицы
- Единицы входных цен (`stoikov_micro_price`, `roll_effective_spread`, `roll_signal`) и диапазоны возвращаемых величин по коду не сверены — см. «Не проверено». Сверять с `.agents/skills/dmarket-api-reference/references/endpoints.md`.

## Как использовать
- Использовать офлайн для проверки формул и юнит-тестов модулей `src/analysis/microstructure/*` и `src/analysis/algo_pack/{hawkes,vpin}.py`.
- Встраивание этих функций в цикл бота описано в навыке `market-microstructure`.
- OFI при офлайн-анализе считать из `bid_count`/`ask_count`; формулы и пороги без бэктеста не менять.
- Скрипты, импортирующие код бота, запускать с `DMARKET_DATA_DIR` во временной папке до импортов и флагами `python -I -B`.

## Безопасность
- Правило «не подглядывать»: предиктивные проверки `OBI/OFI` → доходность на данных 6-недельного теста до финального анализа не запускать.
- Не выполнять запрос к API DMarket самостоятельно. Живое чтение — только после фразы владельца «разрешаю: запрос к API DMarket <эндпоинт> (только чтение, лимит N)».
- Запись на сервер не выполнять никогда; `DRY_RUN=true` не снимать; `.env` не читать (только `.env.example`).

## Справка
- Внешние спецификации не используются; первоисточник формул — указанные файлы в `src/analysis/`.

## Ранее
- Прежняя версия навыка содержала только 10 строк с общей ссылкой на `references/content.md` без указания функций и строк кода.

## Не проверено
- Выполняются ли вызовы `compute_vpin` и `HawkesEstimator` в реальном прогоне бота при текущих настройках флагов.
- Единицы входных цен и диапазоны возвращаемых величин (раздел «Единицы») по коду не сверены.
