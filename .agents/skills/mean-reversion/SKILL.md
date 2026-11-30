---
name: mean-reversion
description: 'Use when writing, reviewing or testing bot code that uses mean-reversion or Hurst exponent logic: OUProcessEstimator, hurst_exponent, regime_with_hurst. Development only: no live API or trading actions. Trigger keywords: "ou_process", "OUProcessEstimator", "hurst_exponent", "regime_with_hurst", "regime_detector". Описывает код бота; живые запросы к API — только по фразе владельца.'
---
# mean-reversion

## Статус
- Статус: **частично** (сверено с кодом на HEAD `a4db07f`).
- Модуль `ou_process.py` **не подключён**: `git grep -n "ou_process" -- src tests` показывает 0 импортёров в `src/` и 0 тестов в `tests/`.
- Экспонента Хёрста (`hurst_exponent`) находится в `regime_detector.py` и **подключена** в `ranking.py` и `microstructure_pipeline.py` (ленивые импорты внутри функций).

## Где в коде
- `src/analysis/algo_pack/ou_process.py:61` — `OUProcessEstimator` (модель Орнштейна-Уленбека, в `src/` не вызывается).
- `src/analysis/algo_pack/regime_detector.py:132` — `hurst_exponent` (R/S-оценка экспоненты Хёрста).
- `src/analysis/algo_pack/regime_detector.py:209` — `regime_with_hurst` (комбинация HMM-режима и `hurst_exponent`).
- `src/core/target_sniping/microstructure_pipeline.py:272` — вызов `hurst_exponent` на `price_history`.
- `src/core/target_sniping/ranking.py:154` — вызов `hurst_exponent` при расчёте скора ранжирования.

## Тесты
- `ou_process.py`: тестов в `tests/` нет.
- `hurst_exponent`: проверяется с моками (`patch("src.analysis.algo_pack.regime_detector.hurst_exponent", ...)`) в `tests/unit/test_ranking.py`.

## Единицы
- `hurst_exponent` возвращает `float | None` (сигнатура `src/analysis/algo_pack/regime_detector.py:132`).
- Единицы входных цен (`prices`, `price_history`) по коду не сверены — см. «Не проверено». Сверять с `.agents/skills/dmarket-api-reference/references/endpoints.md`: у эндпоинтов DMarket центы и USD различаются.

## Как использовать
- Использовать офлайн для чтения, ревью и тестирования `regime_detector.py`, `ranking.py` и `microstructure_pipeline.py`.
- Не менять пороги и формулы `hurst_exponent` / `OUProcessEstimator` без полного бэктеста.
- Не импортировать `ou_process.py` в боевой цикл без отдельного решения владельца.
- Скрипты, импортирующие код бота, запускать с `DMARKET_DATA_DIR` во временной папке до импортов и флагами `python -I -B`.

## Безопасность
- Не выполнять запрос к API DMarket самостоятельно. Живое чтение — только после фразы владельца «разрешаю: запрос к API DMarket <эндпоинт> (только чтение, лимит N)».
- Запись на сервер не выполнять никогда; `DRY_RUN=true` не снимать; `.env` не читать (только `.env.example`).

## Справка
- Точки входа бота: `python -m src` (в `Dockerfile`) и `python -m src.telegram.control_bot` (в `docker-compose.yml`); блок `__main__` в `ou_process.py` является демо-скриптом.

## Ранее
- Прежняя версия навыка указывала, что `hurst_exponent` находится в `ou_process.py`, и не отмечала, что `ou_process.py` не подключён в `src/` и не имеет тестов.

## Не проверено
- Выполняются ли ветки `ranking.py` и `microstructure_pipeline.py` с вызовом `hurst_exponent` при реальном прогоне бота (зависит от флагов и непустого `price_history`).
- Единицы входных цен и диапазоны возвращаемых величин (раздел «Единицы») по коду не сверены.
