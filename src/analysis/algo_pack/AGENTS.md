# Algo Pack — Subsystem Knowledge

## Назначение
`src/analysis/algo_pack/` — библиотека 15 независимых квантовых и статистических моделей для анализа рынка DMarket и расчёта размера позиций.

## Ключевые файлы
- `bayesian_stats.py:199` (`bayesian_kelly`), `:225` (`confidence_weighted_kelly`)
- `ewma.py:23` (`ewma`), `:53` (`ewma_volatility`), `:87` (`ewma_volatility_regime`)
- `garch.py:71` (`GARCH11Estimator`), `hawkes.py:56` (`HawkesEstimator`), `hmm_regime.py:90` (`HMMRegimeDetector`)
- `ou_process.py:61` (`OUProcessEstimator`), `regime_detector.py:40` (`MarkovRegimeDetector`), `:132` (`hurst_exponent`)
- `sell_optimizer.py:76` (`find_optimal_sell_price`), `trend_strength.py:50` (`trend_strength`), `vpin.py:55` (`VPINEstimator`)
- Прочие модули: `event_driven.py:280` (`EventDrivenStrategy`), `info_theory.py:43`, `sliding_window.py:19`, `thompson_sampling.py:109`

## Инварианты
- Чистая математика без сетевых запросов и обращений к `price_db` (известное отклонение: `ou_process.py` и `event_driven.py` импортируют `src.config`).
- Изменение формул/порогов запрещено без полного бэктеста.

## Недавние изменения
- **Ранее:** `spread_optimizer.py` → удалено из рабочего контура (перемещено в `src/_archived/`) без замены в `1055ff9` (2026-08-02); дубликат `sell_optimizer.py`.
- `cb70b75` (2026-11-25): очистка остаточных упоминаний внешних площадок в `src/analysis/algo_pack/event_driven.py`.

## Открытые задачи
- Нет открытых задач роадмапа (B/N) в `src/analysis/algo_pack/`.

## Тесты
- `tests/test_algo_pack.py`.

Последнее обновление: 2026-11-29 (HEAD 913346c)
