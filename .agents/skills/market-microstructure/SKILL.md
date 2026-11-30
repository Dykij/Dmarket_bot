---
name: market-microstructure
description: 'Use when writing, reviewing or testing bot code that integrates microstructure signals into the trading loop: cycle_orchestrator, demand_strategy, filter, microstructure_pipeline, resale, validations. Development only: no live API or trading actions. Trigger keywords: "microstructure_pipeline", "cycle_orchestrator", "demand_strategy", "smart_reprice_signal", "HawkesEstimator", "compute_vpin". Описывает код бота; живые запросы к API — только по фразе владельца.'
---
# market-microstructure

## Статус
- Статус: **подключён** (сверено с кодом на HEAD `a4db07f`; все импорты микроструктуры в цикле бота ленивые — внутри функций).
- Граница с `market-microstructure-traditional`: данный навык описывает встраивание сигналов в цикл бота (`cycle_orchestrator`, `demand_strategy`, `filter` → `microstructure_pipeline`, `resale`, `validations`); сами формулы описаны в `market-microstructure-traditional`.

## Где в коде
- `src/core/target_sniping/cycle_orchestrator.py:131` — ленивый импорт `normalized_obi`, `ofi` как `ofi_func`.
- `src/core/target_sniping/cycle_orchestrator.py:146` — вызов `normalized_obi` по `bid_count`/`ask_count`.
- `src/core/target_sniping/cycle_orchestrator.py:148` — вызов `ofi_func` на основе кэша предыдущего OBI.
- `src/core/target_sniping/demand_strategy.py:27` — импорт из `src.analysis.microstructure.obi` (`normalized_obi`, `ofi`, `obi_z_score`, `queue_imbalance`, `queue_imbalance_signal`, `stoikov_micro_price`).
- `src/core/target_sniping/demand_strategy.py:87` — вызов `ofi` в `_update_obi_history`.
- `src/core/target_sniping/demand_strategy.py:154` — вызов `normalized_obi`.
- `src/core/target_sniping/demand_strategy.py:158` — вызов `obi_z_score`.
- `src/core/target_sniping/demand_strategy.py:160` — вызов `queue_imbalance`.
- `src/core/target_sniping/demand_strategy.py:161` — вызов `queue_imbalance_signal`.
- `src/core/target_sniping/demand_strategy.py:165` — вызов `stoikov_micro_price`.
- `src/core/target_sniping/microstructure_pipeline.py:157` — вызов `check_vol_regime`.
- `src/core/target_sniping/microstructure_pipeline.py:165` — вызов `check_roll_spread`.
- `src/core/target_sniping/microstructure_pipeline.py:180` — ленивый импорт из `src.analysis.algo_pack.hawkes`.
- `src/core/target_sniping/microstructure_pipeline.py:193` — создание `HawkesEstimator`.
- `src/core/target_sniping/microstructure_pipeline.py:197` — вызов `classify_activity_level`.
- `src/core/target_sniping/microstructure_pipeline.py:213` — ленивый импорт из `src.analysis.microstructure.volatility`.
- `src/core/target_sniping/microstructure_pipeline.py:218` — вызов `bollinger_squeeze_signal`.
- `src/core/target_sniping/microstructure_pipeline.py:221` — вызов `bollinger_pctb`.
- `src/core/target_sniping/filter.py:751` — ленивый импорт `adaptive_kelly_fraction`.
- `src/core/target_sniping/filter.py:764` — вызов `adaptive_kelly_fraction`.
- `src/core/target_sniping/resale.py:195` — ленивый импорт `smart_reprice_signal`.
- `src/core/target_sniping/resale.py:199` — вызов `smart_reprice_signal`.
- `src/core/target_sniping/validations.py:111` — ленивый импорт `compute_vpin` (вместе с `compute_cvd`).
- `src/core/target_sniping/validations.py:115` — вызов `compute_vpin`.
- `src/core/target_sniping/validations.py:187` — определение `check_roll_spread`.

## Тесты
- `tests/unit/test_microstructure_pipeline.py`, `tests/unit/test_obi_ofi_pipeline.py`, `tests/unit/test_validations.py`, `tests/unit/test_filter.py`.

## Единицы
- `bid_count` и `ask_count` — счётчики ордеров/офферов.
- Единицы `best_bid`/`best_ask` и диапазоны `normalized_obi`/`queue_imbalance` по коду не сверены — см. «Не проверено». Сверять с `.agents/skills/dmarket-api-reference/references/endpoints.md`.

## Как использовать
- Использовать офлайн для трассировки и тестирования прохождения микроструктурных сигналов через цикл снайпинга.
- OFI при офлайн-анализе считать из `bid_count`/`ask_count`.
- Скрипты, импортирующие код бота, запускать с `DMARKET_DATA_DIR` во временной папке до импортов и флагами `python -I -B`.

## Безопасность
- Правило «не подглядывать»: предиктивные проверки `OBI/OFI` → доходность на данных 6-недельного теста до финального анализа не запускать.
- Не выполнять запрос к API DMarket самостоятельно. Живое чтение — только после фразы владельца «разрешаю: запрос к API DMarket <эндпоинт> (только чтение, лимит N)».
- Запись на сервер не выполнять никогда; `DRY_RUN=true` не снимать; `.env` не читать (только `.env.example`).

## Справка
- Формулы расчёта метрик описаны в навыке `market-microstructure-traditional`.

## Ранее
- Прежняя версия навыка описывала общие концепции CVD/VPIN/Kyle's Lambda без привязки к точкам встраивания в `cycle_orchestrator.py`, `demand_strategy.py`, `microstructure_pipeline.py`, `resale.py` и `validations.py`.

## Не проверено
- Выполняются ли все ленивые импорты и вызовы в реальном цикле работы бота (зависит от конфигурации флагов и входных данных).
- Единицы входных цен и диапазоны возвращаемых величин (раздел «Единицы») по коду не сверены.
