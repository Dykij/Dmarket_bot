---
name: volatility-modeling
description: 'Use when writing, reviewing or testing bot code that uses volatility, GARCH, EWMA Kelly or Bollinger Bands: GARCH11Estimator, garch_forecast_from_prices, adaptive_kelly_fraction, bollinger_pctb, bollinger_squeeze_signal, check_vol_regime. Development only: no live API or trading actions. Trigger keywords: "garch", "GARCH11Estimator", "adaptive_kelly_fraction", "bollinger_pctb", "bollinger_squeeze_signal", "check_vol_regime". Описывает код бота; живые запросы к API — только по фразе владельца.'
---
# volatility-modeling

## Статус
- Статус: **частично** (сверено с кодом на HEAD `a4db07f`).
- Модуль `garch.py` **не подключён**: `git grep -n "garch" -- src` показывает 0 импортёров в `src/` (есть только сам модуль и тесты).
- **Подключены** (ленивыми импортами): `adaptive_kelly_fraction` (`ewma.py` → `filter.py`), `bollinger_pctb` и `bollinger_squeeze_signal` (`microstructure/volatility.py` → `ranking.py`, `microstructure_pipeline.py`), `check_vol_regime` (`validations.py` → `microstructure_pipeline.py`).

## Где в коде
- `src/analysis/algo_pack/garch.py:71` — `GARCH11Estimator` (в `src/` не импортируется).
- `src/analysis/algo_pack/garch.py:433` — `garch_forecast_from_prices` (в `src/` не вызывается).
- `src/analysis/algo_pack/ewma.py:335` — `adaptive_kelly_fraction`.
- `src/core/target_sniping/filter.py:751` — ленивый импорт `adaptive_kelly_fraction`.
- `src/core/target_sniping/filter.py:764` — вызов `adaptive_kelly_fraction`.
- `src/analysis/microstructure/volatility.py:296` — `bollinger_pctb`.
- `src/analysis/microstructure/volatility.py:345` — `bollinger_squeeze_signal`.
- `src/core/target_sniping/ranking.py:119` — ленивый импорт из `src.analysis.microstructure.volatility`.
- `src/core/target_sniping/ranking.py:125` — вызов `bollinger_squeeze_signal`.
- `src/core/target_sniping/ranking.py:126` — вызов `bollinger_pctb`.
- `src/core/target_sniping/microstructure_pipeline.py:50` — поле датакласса `bollinger_pctb: float = 0.5`.
- `src/core/target_sniping/microstructure_pipeline.py:157` — вызов `check_vol_regime`.
- `src/core/target_sniping/microstructure_pipeline.py:213` — ленивый импорт из `src.analysis.microstructure.volatility`.
- `src/core/target_sniping/microstructure_pipeline.py:218` — вызов `bollinger_squeeze_signal`.
- `src/core/target_sniping/microstructure_pipeline.py:221` — вызов `bollinger_pctb`.
- `src/core/target_sniping/validations.py:163` — `check_vol_regime`.

## Тесты
- `GARCH11Estimator`: `tests/unit/test_demand_strategy_v17.py`.
- `adaptive_kelly_fraction`: `tests/test_algo_pack.py`.
- `bollinger_pctb` и `bollinger_squeeze_signal`: `tests/unit/test_ranking.py`.
- `check_vol_regime`: `tests/unit/test_validations.py`, `tests/unit/test_microstructure_pipeline.py`.

## Единицы
- Единицы входных цен (`prices`, `price_history`, `best_ask`) и масштаб возвращаемых величин по коду не сверены — см. «Не проверено». Сверять с `.agents/skills/dmarket-api-reference/references/endpoints.md`: у эндпоинтов DMarket центы и USD различаются.

## Как использовать
- Использовать офлайн для ревью и тестирования расчёта волатильности, Bollinger Bands и `adaptive_kelly_fraction`.
- Не менять пороги и формулы без полного бэктеста; не подключать `garch.py` в `src/` без решения владельца.
- Скрипты, импортирующие код бота, запускать с `DMARKET_DATA_DIR` во временной папке до импортов и флагами `python -I -B`.

## Безопасность
- Не выполнять запрос к API DMarket самостоятельно. Живое чтение — только после фразы владельца «разрешаю: запрос к API DMarket <эндпоинт> (только чтение, лимит N)».
- Запись на сервер не выполнять никогда; `DRY_RUN=true` не снимать; `.env` не читать (только `.env.example`).

## Справка
- Точки входа бота: `python -m src` (`Dockerfile`) и `python -m src.telegram.control_bot` (`docker-compose.yml`).

## Ранее
- Прежняя версия навыка описывала `GARCHEstimator` (фактическое имя в коде — `GARCH11Estimator`), не отражала статус «`garch.py` не подключён» и не содержала ссылок на `ewma.py`, `filter.py`, `ranking.py` и `microstructure_pipeline.py`.

## Не проверено
- Выполняются ли ленивые импорты и вызовы `adaptive_kelly_fraction`, `bollinger_pctb` и `check_vol_regime` в живом цикле бота (зависит от флагов `Config` и наличия истории цен).
- Единицы входных цен и диапазоны возвращаемых величин (раздел «Единицы») по коду не сверены.
