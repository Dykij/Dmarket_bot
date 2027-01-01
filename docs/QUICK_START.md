# Быстрый старт

Актуально на 2026-12-11. Архитектура — `docs/ARCHITECTURE.md` (Current State), изменения — `CHANGELOG.md`.

Бот торгует только на DMarket (`src/core/target_sniping/`); внешних площадок и оракулов нет (`2b8dcc0`, `cb70b75`).

## Режим DRY_RUN

- По умолчанию `DRY_RUN = True` (`src/config.py:241`): бот находит сделки, но не отправляет их.
- Даже при `DRY_RUN=false` бот принудительно вернёт `DRY_RUN=true`, если `ENVIRONMENT` не равен `production` (`src/utils/live_guard.py`; проверку выполняют и `python -m src`, и Telegram-панель). Живая торговля требует обоих: `DRY_RUN=false` и `ENVIRONMENT=production`.
- При `DRY_RUN=false` обязателен `ENCRYPTION_KEY` (`src/utils/vault.py:59-73`).

## Требования

- Docker с Compose v2 (образ `python:3.13-slim`, `Dockerfile:15,44`) или Python 3.14 для локального запуска.
- Ключи DMarket API (public/secret, Ed25519) из настроек аккаунта DMarket.
- Для Telegram-панели — токен бота от @BotFather и ваш числовой Telegram ID.

## Docker (рекомендуется)

```bash
cp .env.example .env              # заполнить переменные из раздела ниже
docker compose up -d              # торговый бот (сервис dmarket_bot)
docker compose logs -f dmarket_bot
docker compose --profile telegram up -d   # + Telegram-панель (сервис telegram_bot)
```

Данные и логи — в `./data` и `./logs` на хосте (`docker-compose.yml`).

## Без Docker

```bash
python3.14 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env
.venv/bin/python -m src                       # торговый бот
.venv/bin/python -m src.telegram.control_bot  # Telegram-панель (отдельный процесс)
```

## Переменные окружения, которые читает код

| Переменная | Где читается | Назначение |
|---|---|---|
| `DMARKET_PUBLIC_KEY`, `DMARKET_SECRET_KEY` | `src/config.py:34-35` | Ключи DMarket API |
| `DRY_RUN` | `src/config.py:241` | `true` по умолчанию |
| `ENVIRONMENT` | `src/utils/live_guard.py` | `production` нужен для живой торговли |
| `ENCRYPTION_KEY` | `src/utils/vault.py:59` | Ключ Fernet; обязателен при `DRY_RUN=false` |
| `TELEGRAM_BOT_TOKEN` | `src/telegram/control_bot/state.py`, `src/risk/error_reporter.py:277` | Токен бота |
| `TELEGRAM_ADMIN_IDS` (или устаревшая `TELEGRAM_ADMIN_ID`) | `src/telegram/control_bot/state.py:51,61` | Кто может управлять ботом; без неё панель не стартует |
| `TELEGRAM_CHAT_ID` | `src/risk/error_reporter.py:278` | Куда слать отчёты об ошибках |
| `HEALTH_PORT`, `HEALTH_HOST`, `HEALTH_USERNAME`, `HEALTH_PASSWORD` | `src/utils/health_server.py` | HTTP `/healthz`, `/readyz`, `/metrics`; выключен, пока `HEALTH_PORT` не задан; по умолчанию `127.0.0.1` |
| `LOG_LEVEL` | `src/__main__.py:40` | `INFO` по умолчанию |

Из `.env.example` 2026-12-23 удалены 82 переменные: 81 ни на что не влияла, а `BOT_VERSION` подменяла версию бота. Из оставшихся бот не использует `OFI_ENABLED`, `PRICE_RANGE_MAX_TITLES` и `PRICE_RANGE_MAX_PAGES`. Старые `AUTO_BUY_ENABLED`, `DAILY_LIMIT`, `MAX_TRADE_VALUE` ничего не ограничивают, даже если остались в вашем `.env`: покупки ограничивают `DRY_RUN` и лимиты риска из раздела «Risk limits» в `.env.example`.

Торговые пороги (`BALANCE_RESERVE_USD`, `MAX_SNIPING_PRICE_*`, `DRAWDOWN_FREEZE_*`, `LOCK_AWARE_*`, `CAPITAL_VELOCITY_*` и др.) — поля `Config` в `src/config.py`; менять их можно только после полного бэктеста (`AGENTS.md`).

## Telegram-панель

Кнопки: START, STOP, BALANCE, STATUS, INVENTORY, PROFITS, PORTFOLIO, SELL-TOP, DAILY, ANALYZE, PRICES, TEST, CLOCK, REFRESH, PANIC, SETTINGS и «ЕЩЁ» (команды без своей кнопки, в том числе `/pnl` и `/chart`). Команды (`src/telegram/control_bot/`): `/start`, `/help`, `/status`, `/balance`, `/inventory`, `/portfolio`, `/pnl`, `/profits`, `/daily`, `/chart`, `/prices`, `/analyze`, `/settings`, `/clock`, `/refresh`, `/test`, `/sell`, `/sell_item`, `/liquidate`, `/panic`, `/start_bot`, `/stop_bot`, `/cancel`, `/errors`, `/notify`.

Все команды есть в меню Telegram. В DRY_RUN `/balance`, `/portfolio` и `/daily` считают деньги вместе с симулированными покупками и продажами (`src/core/cash.py`).

`/errors` показывает до 10 последних ошибок процесса панели с его запуска. `/notify` включает и выключает плановые отчёты и задаёт тихие часы; примеры — в ответе на саму команду.

Нажатия и команды, присланные, пока панель была выключена, при запуске отбрасываются (`drop_pending_updates`), чтобы старое `/start_bot` или `/liquidate` не выполнилось позже.

Предметы с пометкой `exclusive` не продаются автоматически и через `/sell` (`AGENTS.md`, Key Invariants).

## Дальше

- `docs/VPS.md` — запуск на сервере по шагам.
- `docs/deployment.md` — развёртывание и systemd.
- `docs/TROUBLESHOOTING.md` — типичные ошибки.
- `docs/SECURITY.md` — ключи, доступ, экстренная остановка.
