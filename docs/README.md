# 📚 DMarket Quantitative Engine Documentation

Актуально на 2026-11-29 (HEAD `fbc8663`). Текущее состояние — `docs/ARCHITECTURE.md` (`Current State`), изменения — `CHANGELOG.md`.

## Состав документации

| Документ | Описание |
|----------|----------|
| [ARCHITECTURE.md](ARCHITECTURE.md) | Архитектура v14.9 Value Scanner Engine |
| [DMARKET_API_FULL_SPEC.md](DMARKET_API_FULL_SPEC.md) | Полная спецификация DMarket API v2 |
| [API_COMPLETE_REFERENCE.md](API_COMPLETE_REFERENCE.md) | Краткий справочник всех API эндпоинтов |
| [STEAM_API_REFERENCE.md](STEAM_API_REFERENCE.md) | Справочник Steam Web API |
| [TELEGRAM_BOT_API.md](TELEGRAM_BOT_API.md) | Документация Telegram Bot API |
| [SECURITY.md](SECURITY.md) | Руководство по безопасности |
| [QUICK_START.md](QUICK_START.md) | Быстрый старт (Docker + bare metal) |
| [TROUBLESHOOTING.md](TROUBLESHOOTING.md) | Решение типичных проблем |
| [deployment.md](deployment.md) | Развёртывание |
| [STRATEGY_ROADMAP.md](STRATEGY_ROADMAP.md) | Стратегия и roadmap v14.9 |

## Стратегия бота (DMarket-only)

Бот работает исключительно внутри DMarket (`src/core/target_sniping/`):
- **Ранее:** `oracle` (`oracle_ask`, внешние площадки) → заменено на DMarket-only логику (`agg_prices` в `src/core/target_sniping/filter.py`, `resale_prod.py`, `resale_pipeline.py`) в `2b8dcc0` (2026-08-05; дочистка в `cb70b75`–`36de495`, 2026-11-25–2026-11-26). **Причина:** стратегия работает строго внутри DMarket без внешних оракулов.
- Комиссия в торговых решениях: `FEE_RATE = 0.05` (`src/config.py:42`, `src/utils/fee_utils.py:28`); observe-only парсер `/exchange/v1/customized-fees` реализован в `src/utils/fee_schedule.py:20` (`26f4843`, живое наблюдение Ф5.1 — `defaultFee` 10%, `reducedFees` 2%, к решениям не подключён).
- 6-недельный `DRY_RUN` тест OBI/OFI (`src/collector/obi_collector.py`, сбор 2026-10-08…11-19, остановлен 2026-11-21) значимого сигнала не выявил (решение владельца).

## Состояние экспериментальных модулей

- **Ранее:** `src/reflexion`, `src/workflow`, `src/sandbox`, `src/cot_audit` → удалены из `src/` без замены в боевом контуре в `ae6edd7` (2026-08-03, перенесены в `research/`).
- **Integration Facade (`src/integration/agent_facade.py:46`):** изолирован, в продакшен-коде `src/` не импортируется (`0` импортов).