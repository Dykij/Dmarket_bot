# Быстрый старт: DMarket Quantitative Engine (v14.9)

Актуально на 2026-11-28 (HEAD `3a1174d`). Изменения — `CHANGELOG.md`.

**Дата**: Июнь 2026 г.
**Версия**: 14.9.0
**Концепция**: Value Detection Scanner + Spread Sniper (dual-signal)

---

## ⚠️ РЕЖИМ БЕЗОПАСНОСТИ: DRY_RUN

По умолчанию бот запускается в режиме **DRY_RUN=true**.
- ✅ **Симуляция**: Бот находит сделки, но не отправляет их на биржу.
- ✅ **Ваш баланс защищен**.
- 🔴 **LIVE**: Для реальной торговли установите `DRY_RUN=false` в файле `.env` только после 48 часов успешных тестов.

---

## 📋 Предварительные требования

- ✅ Docker 20.10+ **или** Python 3.14 (Docker: `python:3.13-slim`)
- ✅ Telegram Bot Token ([@BotFather](https://t.me/BotFather))
- ✅ DMarket API Keys ([DMarket Profile](https://dmarket.com/profile/api))
- ✅ **Ранее:** внешние оракулы (`multi_source_oracle.py`, `csfloat_oracle.py`, `steam_oracle.py`, `waxpeer_oracle.py`) → заменено в торговом контуре на DMarket `agg_prices` (`filter.py`, `resale_prod.py`, `resale_pipeline.py`) в `2b8dcc0` (2026-08-05); остаточные ссылки и `*_API_KEY` очищены в `cb70b75`–`36de495` (2026-11-25–2026-11-26). **Причина:** стратегия ограничена DMarket OBI/OFI (решение владельца). **Подробности:** `CHANGELOG.md`, записи 2026-08-05 и 2026-11-26.
- ✅ Мини-ПК или Raspberry Pi 4/5 с Linux

---

## 🛠 Быстрый старт (Docker — рекомендовано)

```bash
git clone https://github.com/Dykij/Dmarket_bot.git
cd Dmarket_bot
cp .env.example .env
# Заполните ключи в .env:
#   DMARKET_PUBLIC_KEY, DMARKET_SECRET_KEY, TELEGRAM_BOT_TOKEN

docker compose up -d          # запуск торгового бота
docker compose logs -f        # смотреть логи
docker compose --profile telegram up -d   # + Telegram admin (опционально)
```

---

## 🛠 Быстрый старт (без Docker)

```bash
# 1. Клонирование
git clone https://github.com/Dykij/Dmarket_bot.git
cd Dmarket_bot

# 2. Виртуальное окружение
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# 3. Конфигурация
cp .env.example .env
# Заполните ключи

# 5. Запуск
python -m src
```

---

## 🔑 Конфигурация (.env)

Минимальный `.env` для запуска:

```env
# КЛЮЧИ (обязательно)
DMARKET_PUBLIC_KEY=your_key
DMARKET_SECRET_KEY=your_secret
TELEGRAM_BOT_TOKEN=your_bot_token
ENCRYPTION_KEY=your_fernet_key

# РЕЖИМ
DRY_RUN=true
```

Полный список — в `.env.example`.

---

## 🧬 v14.9 Новые возможности

### Balance-Aware Trading (v14.4+)
- **Dynamic Max Price**: `max($5.00, balance × 10%)`. При $43 → $5, при $500 → $50
- **Reserve Buffer**: $5 всегда неприкосновенны (снижено с $10 в v14.9)
- **Half Kelly**: Келли (50%) для размера позиции
- **Drawdown Freeze**: При просадке >15% — стоп покупок
- **Capital Velocity**: Минимум 0.5× оборота/неделю

### Стратегия и сканер
- **Single-Venue DMarket**: **Ранее:** `value_pipelines.py` и `multi_source_oracle.py` → `value_pipelines.py` удалён без замены из рабочего контура в `1055ff9` (2026-08-02, дубликат `filter.py`), а внешние оракулы удалены и заменены в `filter.py`/`resale_prod.py`/`resale_pipeline.py` на DMarket `agg_prices` в `2b8dcc0` (2026-08-05), с очисткой остатков в `cb70b75`–`36de495` (2026-11-25–2026-11-26). **Причина:** стратегия ограничена DMarket (решение владельца). **Подробности:** `CHANGELOG.md`, записи 2026-08-05 и 2026-11-26.
- **OBI & Spread**: Внутрирыночный анализ стакана и спреда на DMarket (`src/core/target_sniping/`)
- **Relaxed Microstructure**: HFT фильтры настраиваются в `src/config.py`

### Docker
- Multi-stage build для x86_64 + ARM64 (Raspberry Pi, Celeron)
- Health check `/healthz`, memory limits, persistent volumes

### Архитектура
- Модули: `microstructure` (4 файла), `target_sniping` (`src/core/target_sniping/`), `dmarket_api_client` (`src/api/dmarket_api_client/`)
- Telegram: панель управления и команды в `src/telegram/control_bot/`

---

## 📡 Основные команды Telegram (16 кнопок)

| Кнопка | Действие |
|---|---|
| STATUS | Текущий статус + баланс |
| INVENTORY | Просмотр инвентаря |
| BALANCE | Баланс и динамика |
| SELL-TOP | Продажа топ-предмета |
| ANALYZE | Анализ сделок |
| TEST | Тестовый цикл |
| PRICES | Цены на предметы |
| CLOCK | Синхронизация времени |
| REFRESH | Обновление данных |
| PANIC | Отмена всех ордеров |
| STOP/START | Стоп/пуск торговли |
| HELP | Справка по командам |
| LOGOUT | Выход из админ-панели |
| DONATE | Ссылка на донат |
| CANCEL | Отмена операции |


🦅 *DMarket Quantitative Engine | v14.9 | June 2026*
