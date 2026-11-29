# Microstructure Analysis Subsystem — Subsystem Knowledge

## Назначение
`src/analysis/microstructure/` — чистые функции анализа стакана DMarket (OBI/OFI, микро-волатильность, объём/VWAP, композитные сигналы).

## Ключевые файлы
- `src/analysis/microstructure/obi.py:21` (`stoikov_micro_price`), `:113` (`normalized_obi`), `:135` (`ofi`), `:226` (`reservation_price`)
- `src/analysis/microstructure/signals.py:16` (`smart_reprice_signal`), `:69` (`composite_buy_score`)
- `src/analysis/microstructure/volatility.py:60` (`kyle_lambda`), `:144` (`realized_vol_std`), `:265` (`bollinger_bands`)
- `src/analysis/microstructure/volume.py:21` (`compute_vwap`), `:52` (`vwap_bands`), `:129` (`compute_vpin`)
- Фасад: `src/analysis/microstructure.py` → реэкспорт через `src/analysis/microstructure/__init__.py`

## Инварианты
- Чистые функции: никаких сетевых вызовов и чтений БД; векторные вычисления, без медленных циклов.
- Источник данных — только DMarket; изменения в `obi.py` и `signals.py` требуют полного бэктеста до деплоя.

## Недавние изменения
- `decbc6e` (2026-08-01): отклонение предметов с `ask_count=0` в `src/analysis/microstructure/obi.py`.

## Открытые задачи
- Нет открытых задач роадмапа (B/N) в `src/analysis/microstructure/`.

## Тесты
- `tests/unit/test_microstructure_pipeline.py`, `tests/unit/test_obi_ofi_pipeline.py`.

Последнее обновление: 2026-11-29 (HEAD 913346c)
