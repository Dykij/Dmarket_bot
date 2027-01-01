# 📚 DMarket Quantitative Engine Documentation

Актуально на 2027-01-01. Текущее состояние — `docs/ARCHITECTURE.md` (`Current State`), изменения — `CHANGELOG.md`.

## Состав документации

| Документ | Описание |
|----------|----------|
| [ARCHITECTURE.md](ARCHITECTURE.md) | Архитектура и текущее состояние (Current State) |
| [DMARKET_API_FULL_SPEC.md](DMARKET_API_FULL_SPEC.md) | Справочник API DMarket v2.0.0: все 30 операций, единицы цен, лимиты, что использует бот (первичный источник — https://docs.dmarket.com/v1/swagger.html) |
| [DATABASE.md](DATABASE.md) | Базы SQLite: схема, миграции, копии |
| [CS2_FINANCIAL_INSTRUMENTS.md](CS2_FINANCIAL_INSTRUMENTS.md) | Рыночные метрики CS2 (стакан, VPIN, CVD, float) |
| [SECURITY.md](SECURITY.md) | Безопасность: DRY_RUN, ключи, доступ к Telegram |
| [QUICK_START.md](QUICK_START.md) | Быстрый старт (Docker и без Docker) |
| [TROUBLESHOOTING.md](TROUBLESHOOTING.md) | Решение типичных проблем |
| [deployment.md](deployment.md) | Развёртывание |
| [VPS.md](VPS.md) | Запуск на сервере по шагам (только симуляция) |
| [MODULE_MANIFEST.yaml](MODULE_MANIFEST.yaml) | Реестр модулей |
| [STRATEGY_ROADMAP.md](STRATEGY_ROADMAP.md) | Стратегия и roadmap |

- **Ранее:** `API_COMPLETE_REFERENCE.md` (REST API бота, которого нет), `TELEGRAM_BOT_API.md` (копия справочника Telegram 9.2), `API_ANALYSIS.md`, `ANALYSIS_TYPES.md` (общая методология; есть скиллы `archy-check`, `security-audit`, `python-asyncio`) → удалены 2026-12-11.

## Стратегия бота (DMarket-only)

Бот работает исключительно внутри DMarket (`src/core/target_sniping/`):
- **Ранее:** `oracle` (`oracle_ask`, внешние площадки) → заменено на DMarket-only логику (`agg_prices` в `src/core/target_sniping/filter.py`, `resale_prod.py`, `resale_pipeline.py`) в `2b8dcc0` (2026-08-05; дочистка в `cb70b75`–`36de495`, 2026-11-25–2026-11-26). **Причина:** стратегия работает строго внутри DMarket без внешних оракулов.
- Комиссия в торговых решениях: реальная по названию из `/exchange/v1/customized-fees` (`src/utils/fee_utils.py:118`), вне списка и при сбое 10% (`:28`). `Config.FEE_RATE` = 5% в решениях не участвует (с 2026-12-16).
- 6-недельный `DRY_RUN` тест OBI/OFI (`src/collector/obi_collector.py`, сбор 2026-10-08…11-19, остановлен 2026-11-21) значимого сигнала не выявил (решение владельца). Сейчас идёт сбор `data-v2` сборщиком 1.3, до 2027-02-17 00:00 UTC; потом владелец утверждает критерии, и делается один прогон бэктеста.

## Состояние экспериментальных модулей

- **Ранее:** `src/reflexion`, `src/workflow`, `src/sandbox`, `src/cot_audit` → удалены из `src/` без замены в боевом контуре в `ae6edd7` (2026-08-03, перенесены в `research/`).
- **Ранее:** `src/integration` (фасад к удалённым модулям, `0` импортов) → удалён без замены 2026-12-16.

---

## Историческая версия документа (до 2026-11-29, из `fbc8663`)

> Историческая запись. Не обновляется. Факты ниже верны на дату их написания (v14.9 — июнь 2026, шапка v17.3 — 2026-08-05); многое с тех пор удалено или заменено (внешние оракулы — `2b8dcc0`, x1–x5; модули reflexion/workflow/sandbox/cot_audit перенесены в `research/` — `ae6edd7`). Текущее состояние — разделы выше, `docs/ARCHITECTURE.md` (Current State) и `CHANGELOG.md`.

## 📚 DMarket Quantitative Engine Documentation (v14.9)

**Версия:** 14.9 | **Последнее обновление:** Июнь 2026

### Состав документации

| Документ | Описание |
|----------|----------|
| [ARCHITECTURE.md](ARCHITECTURE.md) | Архитектура v14.9 Value Scanner Engine |
| [DMARKET_API_FULL_SPEC.md](DMARKET_API_FULL_SPEC.md) | Полная спецификация DMarket API v2 |
| `API_COMPLETE_REFERENCE.md` (удалён 2026-12-11) | Краткий справочник всех API эндпоинтов |
| `TELEGRAM_BOT_API.md` (удалён 2026-12-11) | Документация Telegram Bot API |
| [SECURITY.md](SECURITY.md) | Руководство по безопасности |
| [QUICK_START.md](QUICK_START.md) | Быстрый старт (Docker + bare metal) |
| [TROUBLESHOOTING.md](TROUBLESHOOTING.md) | Решение типичных проблем |
| [deployment.md](deployment.md) | Развёртывание |
| [STRATEGY_ROADMAP.md](STRATEGY_ROADMAP.md) | Стратегия и roadmap v14.9 |

### Стратегия бота (v14.9)

Бот работает как **Value Detection Scanner + Spread Sniper**:

1. **Value Scanner (Primary):**
   - Поиск редких предметов (float, pattern, stickers) на DMarket
   - Оценка fair_price = oracle_ask × rarity_premium
   - Покупка если fair_price > ask × (1 + fee + margin)

2. **Spread Sniper (Secondary):**
   - Классический intra-market spread arbitrage
   - Fallback когда Value signal не сработает

#### Dual-Signal Pipeline

```
Item Scanned
    ├── Value Signal:
    │   ├── Float premium? (FN-0, dirty BS)
    │   ├── Pattern premium? (Ruby, Blue Gem)
    │   ├── Sticker combo? (4× same)
     │   └── est_sell = oracle_ask × premium_mult
    │       └── BUY if est_sell > ask × cost
    │
    └── Spread Signal (fallback):
        └── best_bid > best_ask × margin
            └── BUY at ask, list at bid
```

#### Отключённые HFT-фильтры (v14.9)

Для Value Scanner стратегии строгие микроструктурные фильтры отключены:
- OBI, OFI, VWAP, CVD, VPIN, Roll, Adverse Selection, Vol Regime
- Эти фильтры применимы только к HFT/спред-стратегиям
- Для Value Scanner они искусственно ограничивают находки

#### Включённые фильтры (v14.9)

- Bait/Spoof Detection
- Liquidity (MIN_TOTAL_SALES=3)
- Pump Detection
- Drawdown Freeze
- Kelly Sizing
- Lock-Aware Cap
- Capital Velocity

### Новые модули (v14.9)

#### Reflexion Layer (`src/reflexion/`)
State/Snapshot паттерн с rollback через git или content-based backup.

#### Workflow Chains (`src/workflow/`)
Async pipeline с Conductor паттерном для декомпозиции на подагенты.

#### Bash Sandbox (`src/sandbox/`)
Безопасное выполнение shell команд с timeout и фильтрацией.

#### CoT Audit (`src/cot_audit/`)
Форматирование chain-of-thought рассуждений и инкрементальный кэш метаданных.

#### Integration Facade (`src/integration/`)
Единый интерфейс для всех подсистем: `safe_bash()`, `get_cot_markdown()`, `create_snapshot()`.


🦅 *DMarket Quantitative Engine | v14.9 | June 2026*
