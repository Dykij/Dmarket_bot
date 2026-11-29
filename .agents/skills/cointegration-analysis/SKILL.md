---
name: cointegration-analysis
description: "\u0418\u0441\u043F\u043E\u043B\u044C\u0437\u043E\u0432\u0430\u0442\u044C \u0434\u043B\u044F \u0430\u043D\u0430\u043B\u0438\u0437\u0430 \u043F\u0430\u0440\u043D\u043E\u0439 \u043A\u043E\u0438\u043D\u0442\u0435\u0433\u0440\u0430\u0446\u0438\u0438 \u0438 \u0441\u043F\u0440\u0435\u0434-\u0442\u0440\u0435\u0439\u0434\u0438\u043D\u0433\u0430 \u0432 \u043C\u043E\u0434\u0443\u043B\u0435 target_sniping. Use when performing pairwise or multivariate cointegration tests (like Engle-Granger or Johansen) to identify mean-reverting pairs."
---
# Коинтеграционный анализ пар (DMarket)

Коинтеграция — статистическое свойство двух временных рядов, при котором их линейная комбинация является стационарной. В контексте CS2/DMarket это означает, что цены двух разных предметов связаны фундаментальной экономической зависимостью и не могут расходиться бесконечно далеко.

## Кандидаты для пар (Pairs Trading) на CS2

1. **Взаимозаменяемое оружие (Substitutes)**: M4A1-S vs M4A4 (классический пример спреда, сходящегося после каждого патча от Valve).
2. **Скины разного износа**: Factory New (FN) vs Minimal Wear (MW) одного и того же скина (например, AK-47 | Redline).
3. **Предметы одной коллекции (Collections)**: Разные предметы одинаковой редкости из коллекции, снятой с дропа (Cobblestone, Gods and Monsters).
4. **Кейс и его топ-скин**: Отношение цены кейса к ожидаемой стоимости выпадения (EV).

## Реализация (algo_pack)

> **Ранее:** `src/analysis/algo_pack/pair_trading.py` → перенесён в `src/_archived/pair_trading.py` (`PairTradingEstimator`) без использования в рабочем контуре в `1055ff9` (2026-08-02).

Архивный паттерн калибровки (в рабочем `src/analysis/algo_pack/` отсутствует):

```python
from src._archived.pair_trading import PairTradingEstimator

estimator = PairTradingEstimator()
# params = estimator.calibrate(returns_ak47_fn, returns_ak47_mw)
```

## Интеграция

- Используется для статистического арбитража.
- Тесты `tests/test_new_algo_modules.py` (`test_calibrate_*`) удалены 2026-09-12 (коммит 4b2bb62); тестов `test_*cointegr*` в репозитории сейчас нет.
- Опирается на `TRACKED_TITLES` из `src/config.py` для отбора валидных пар.
