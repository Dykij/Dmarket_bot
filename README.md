<div align="center">

# DMarket Quantitative Engine

Актуально на 2026-12-19 (HEAD `287872d7`). Изменения — `CHANGELOG.md`.

### Order Book Imbalance (OBI) Trading Bot for DMarket Marketplace

![Python](https://img.shields.io/badge/Python-3.14-3776AB?logo=python&logoColor=white)
![Strategy](https://img.shields.io/badge/Strategy-OBI%20Demand-44CC11)
![Version](https://img.shields.io/badge/Version-17.11-purple)

*Автономная торговая система на основе Order Book Imbalance (OBI) сигналов.*
*Статус: исследование, `DRY_RUN`. Прибыльность стратегии не подтверждена, см. [результаты проверки](#результаты-проверки).*

</div>

---

## Содержание

- [О проекте](#о-проекте)
- [Торговая стратегия](#торговая-стратегия)
- [Установка и настройка](#установка-и-настройка)
- [Мониторинг](#мониторинг)
- [Конфигурация](#конфигурация)
- [Архитектура](#архитектура)
- [Backtest](#backtest)
- [Лицензия](#лицензия)

---

## О проекте

DMarket Quantitative Engine — это автономный торговый бот для площадки DMarket,
который отбирает предметы по **Order Book Imbalance (OBI)**: соотношению заявок на покупку и лотов на продажу.

### Ключевые особенности

| Особенность | Описание |
|---|---|
| **OBI Strategy** | Queue Imbalance (Gould & Bonart 2016); Stoikov Micro-Price (2017) считается, но на решение не влияет |
| **Demand-Based** | Отбор по спросу: bid_count / ask_count не ниже порога своей цены |
| **Adaptive Thresholds** | Пороги по ценовым сегментам ($0.50-$20) |
| **Stop-Loss** | Срабатывает при падении витрины на 5%; цена продажи не ниже убытка 15% после комиссии |
| **Peak Avoidance** | Штраф к оценке, если цена выше 7-дневной медианы больше чем на 15% |
| **Алгоритмы** | `src/analysis/algo_pack/`: Hawkes, HMM, EWMA, байесовская статистика, режим и сила тренда |
| **Microstructure-фильтры** | `src/analysis/microstructure/`; строгий набор по умолчанию выключен (`STRICT_MICROSTRUCTURE_FILTERS=False`) |
| **Ed25519 подпись** | Подпись запросов через PyNaCl Ed25519 |

### Стек технологий

| Компонент | Технология |
|-----------|-----------|
| Язык | Python 3.14 (Docker: `python:3.13-slim`) |
| Подпись | PyNaCl + Ed25519 |
| БД | SQLite (WAL mode) |
| API | DMarket REST API v2 |
| Логирование | structlog |
| Мониторинг | Telegram Bot (aiogram 3.x) |

---

## Торговая стратегия

### Академическое обоснование

Стратегия основана на **Order Book Imbalance (OBI)** — микроструктурном сигнале,
который на биржах с узким спредом предсказывает следующее движение цены по соотношению
покупателей и продавцов в стакане. На DMarket эта связь не подтвердилась
(см. [результаты проверки](#результаты-проверки)).

**Источники:**
- **Gould, M. & Bonart, J.** (2016). "Queue Imbalance as a One-Tick-Ahead Price Predictor"
- **Stoikov, S.** (2017). "The Micro-Price: A High Frequency Estimator of Future Prices"
- **Cont, R., Kukanov, A., Stoikov, S.** (2014). "The Price Impact of Order Book Events"
- **Avellaneda, M., Stoikov, S.** (2008). "High-Frequency Trading in a Limit Order Book"

### Как работает стратегия

```
1. Получить агрегированные данные DMarket (bid_count, ask_count, best_bid, best_ask)
2. Рассчитать Queue Imbalance: Q = bid_count / ask_count
3. Отсеять Q ниже порога своей цены (таблица ниже)
4. Рассчитать нормированный OBI: obi = (bid_count - ask_count) / (bid_count + ask_count)
5. Проверить объём, спред и расчётный срок удержания
6. Peak avoidance: снизить оценку на 15% (10% при росте), если цена >15% выше 7-дневной медианы
7. Проверить прибыль после комиссии: best_bid должен превышать ask на комиссию и маржу
8. Купить по цене ask; предмет заблокирован 7 дней (правило DMarket)
9. После блокировки выставить на витрину; переоценка раз в сутки, стоп-лосс, тейк-профит
```

### Параметры стратегии

| Параметр | Значение | Описание |
|----------|----------|----------|
| Комиссия продажи | по списку DMarket, иначе 10% | `src/utils/fee_utils.py`; скидка учитывается, только если действует после блокировки |
| Блокировка | 7 дней | `TRADE_LOCK_HOURS=168`; продать раньше нельзя |
| Стоп-лосс | падение витрины на 5% | Срабатывает только после блокировки |
| Предел убытка | 15% после комиссии | `STOP_LOSS_MAX_LOSS_PCT` |
| Peak penalty | 15% | Штраф к оценке, а не запрет покупки |

### Адаптивные пороги по цене

| Цена предмета | Min Q | Min Volume | Max Hold |
|--------------|-------|------------|----------|
| < $2.00 | 1.5x | 5 | 10 дней |
| $2.00 - $5.00 | 2.0x | 10 | 7 дней |
| > $5.00 | 2.5x | 15 | 5 дней |

Max Hold сравнивается с расчётным сроком `(комиссия + MIN_SPREAD_PCT) / min(Q × 0.5, 5)`, а не с
фактическим. При комиссии 10% и спреде 6% он фактически требует Q не ниже 3.2, 4.6 и 6.4.

### Результаты проверки

Данные: 300 предметов, снимки стакана 2026-10-08…2026-11-21 (с P2P-лотами) и 62 345 сделок
`last-sales`. Комиссия 10%, блокировка 7 дней.

| Правило | Средний результат сделки после комиссии |
|---|---|
| Купить с витрины при Q из таблицы, продать с витрины | от −26.8% [−29.9; −23.9] до −21.7% [−25.0; −18.8] |
| То же без отбора по Q (контроль) | от −21.1% [−23.1; −19.4] до −16.3% [−18.1; −14.7] |
| Купить заявкой, продать с витрины | не доказано: знак зависит от чистой цены витрины |

В скобках 95% интервал по предметам; «от» — осторожное исполнение, «до» — оптимистичное.

- Q почти не связан с ростом цены за 7 дней: ранговая корреляция 0.03.
- Условие прибыли из шага 7 на данных без P2P-лотов почти не выполняется, поэтому бот не покупает.
  Это защита от убыточных сделок, а не ошибка: пороги не ослаблять без нового бэктеста.
- Следующая проверка — на данных сборщика 1.3 (витрина без P2P-лотов, сделки, комиссии).

---

## Установка и настройка

### Требования

- Python 3.14 (или Docker `python:3.13-slim`)
- DMarket API ключи

### Установка

```bash
# Клонировать репозиторий
git clone https://github.com/your-repo/Dmarket_bot-main.git
cd Dmarket_bot-main

# Создать виртуальное окружение
python -m venv .venv
source .venv/bin/activate

# Установить зависимости
pip install -r requirements.txt
```

### Настройка

Создать `.env` файл:

```bash
# DMarket API
DMARKET_PUBLIC_KEY=your_public_key
DMARKET_SECRET_KEY=your_secret_key

# Telegram (опционально)
TELEGRAM_BOT_TOKEN=your_bot_token
TELEGRAM_ADMIN_IDS=your_user_id

# Режим работы
DRY_RUN=true
ENVIRONMENT=development
```

### Запуск

```bash
# DRY RUN режим (без реальных сделок)
DRY_RUN=true python -m src

# Production режим
DRY_RUN=false python -m src
```

---

## Мониторинг

### Telegram команды

| Команда | Описание |
|---------|----------|
| `/start` | Открыть панель управления |
| `/start_bot` | Запустить цикл снайпинга |
| `/stop_bot` | Остановить цикл снайпинга |
| `/status` | Текущий статус бота и equity |
| `/balance` | Реальный баланс DMarket |
| `/inventory` | Просмотр инвентаря |
| `/portfolio` | Обзор портфеля |
| `/pnl` | Прибыль/убыток по стратегиям |
| `/liquidate` | Продать весь незаблокированный инвентарь, кроме личных предметов с неизвестной ценой; `exclusive` ⭐ — отдельной кнопкой (спрашивает подтверждение) |
| `/panic` | Экстренная остановка и отмена ордеров |
| `/errors` | Последние ошибки процесса панели |
| `/notify` | Плановые отчёты и тихие часы |

Полный список — `/help` и меню Telegram; описание — [docs/QUICK_START.md](docs/QUICK_START.md).

### Метрики

Подтверждённых целевых значений нет: прежние (win rate >55%, удержание 1-3 дня) не проверялись,
а удержание меньше 7 дней невозможно из-за блокировки.

---

## Конфигурация

### Основные параметры

| Параметр | Значение по умолчанию | Описание |
|----------|----------------------|----------|
| `DEMAND_STRATEGY_ENABLED` | `True` | Включить OBI стратегию |
| `DEMAND_MAX_HOLD_DAYS` | `3.0` | Срок, после которого стоп продаёт предмет; короче блокировки |
| `DEMAND_ADAPTIVE_THRESHOLDS` | `True` | Адаптивные пороги по цене |
| `MAX_SNIPING_PRICE_USD` | `25.00` | Максимальная цена предмета |
| `MIN_SPREAD_PCT` | `6.0` | Минимальный спред, % |
| `FEE_RATE` | `0.05` | Не используется в решениях |
| `TARGET_FEE_RATE` | `0.025` | Не используется в решениях |
| `WITHDRAWAL_FEE_RATE` | `0.0` | Комиссия вывода (0%: стратегия внутри DMarket) |

### Параметры риск-менеджмента

| Параметр | Значение | Описание |
|----------|----------|----------|
| `STOP_LOSS_PCT` | `10.0` | Стоп-лосс (%); 5 п.п. из него заложены на комиссию |
| `TAKE_PROFIT_PCT` | `15.0` | Тейк-профит (%) |
| `BALANCE_RESERVE_USD` | `5.00` | Резерв баланса |
| `KELLY_ENABLED` | `True` | Kelly Criterion для размера позиции |
| `KELLY_FRACTION` | `0.50` | Half Kelly (50%) |

---

## Архитектура

### Структура проекта

```
src/
├── analysis/                    # Алгоритмы и индикаторы
│   ├── algo_pack/              # HMM, Hawkes, EWMA, etc.
│   └── microstructure/         # OBI, OFI, VWAP, VPIN
├── api/                        # API клиенты
│   └── dmarket_api_client/     # DMarket REST API v2
├── core/
│   └── target_sniping/         # Торговый пайплайн
│       ├── demand_strategy.py  # OBI стратегия (v17.2)
│       ├── filter.py           # Фильтрация кандидатов
│       ├── position_guard.py   # Stop-loss, take-profit
│       └── execution.py        # Исполнение сделок
├── db/                         # SQLite база данных
├── risk/                       # Риск-менеджмент
└── telegram/                   # Telegram бот мониторинга
```

### Пайплайн (один цикл, ~30 секунд)

```
Scanner → Aggregated Prices → OBI Filter → Demand Score → Peak Check → Execute
   │           │                  │              │             │           │
   │     bid/ask counts   Q >= порога?    score calc    median check   buy/sell
   │           │                  │              │             │           │
   └───────────┴──────────────────┴──────────────┴─────────────┴───────────┘
```

---

## Backtest

Офлайн-бэктест v2 (`backtest/`) запускает логику бота в изолированном процессе без сети и без чтения `.env` (подробнее см. `docs/ARCHITECTURE.md`, раздел «Backtest v2 (offline)»).

Схема «купить заявкой, продать с витрины» на реальных сделках — `backtest/maker_scheme.py`.

### Команды CLI

```bash
# Справка по одиночному прогону (isolated mode)
.venv/bin/python -I -B backtest/run_one.py --help

# Одиночный прогон
.venv/bin/python -I -B backtest/run_one.py \
  --snapshots-dir <SNAPSHOTS_DIR> \
  --output-json <OUTPUT_JSON> \
  --mode {M0,M1,M1-E3,M1-S0} \
  --start-balance <START_BALANCE> \
  --min-run-id <MIN_RUN_ID>

# Справка по запуску матрицы 4x2 (M0, M1, M1-E3, M1-S0 x $43/$1000)
.venv/bin/python -B -m backtest.run_matrix --help

# Запуск матрицы 4x2 (константа замороженного датасета в backtest/run_matrix.py:38 — ed8c5f6d512bb9e59d7dba2b1857efcb286ed994)
.venv/bin/python -B -m backtest.run_matrix \
  --data-commit <DATA_COMMIT> \
  --expect-tree-hash <EXPECT_TREE_HASH> \
  --expect-files <EXPECT_FILES> \
  --out-dir <OUT_DIR> \
  --i-understand-single-run

# Ручной синтетический бенчмарк (300 titles x 120 ticks)
PYTHONPATH=. .venv/bin/python -B backtest/bench.py
```

### Тесты

```bash
# Все тесты бэктеста
.venv/bin/pytest tests/backtest/

# Регрессионный тест гонки чтений price_history
.venv/bin/pytest tests/unit/test_price_history_race.py
```

---

## Лицензия

MIT License — см. [LICENSE](LICENSE) для деталей.

---

<div align="center">

**DMarket Quantitative Engine v17.2** | Order Book Imbalance Strategy

</div>
