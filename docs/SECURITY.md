# Безопасность

Актуально на 2027-01-01. Инварианты проекта — `AGENTS.md`; архитектура — `docs/ARCHITECTURE.md`.

## Торговля на реальных деньгах

- `DRY_RUN = True` по умолчанию (`src/config.py:241`). Отключать — только по явному решению владельца.
- Двойной замок: при `DRY_RUN=false` и любом `ENVIRONMENT`, кроме `production` (в том числе пустом или не заданном), бот принудительно возвращает `DRY_RUN=true` (`src/utils/live_guard.py`). Проверку выполняют оба входа: `python -m src` и Telegram-панель.
- Пороги и формулы торговли меняются только после полного бэктеста (`AGENTS.md`).
- `exclusive`-предметы никогда не продаются автоматически (stop-loss, take-profit, автолистинг, `/sell`; `src/core/target_sniping/position_guard.py`, `resale.py`, `resale_pipeline.py`).

### Встроенные ограничители покупок

Проверки `RiskManager.pre_trade_check` (`src/risk/risk_manager.py`) блокируют покупку, если:

| Условие | Сообщение в логе |
|---|---|
| Сделок за день ≥ `MAX_DAILY_TRADES` (200) | дневной лимит сделок |
| Дневной убыток ≥ `MAX_DAILY_LOSS_USD` ($10) | `Daily loss limit hit: …` |
| Открытых позиций ≥ `MAX_CONCURRENT_POSITIONS` (50); сейчас не срабатывает: число позиций в проверку не передаётся, считается 0 | `Concurrent positions cap reached: …` |
| Капитал ≤ 0 | `Zero or negative equity: …` |
| Сумма покупки > доступного баланса за вычетом резерва `BALANCE_RESERVE_USD` ($5) | `Insufficient balance: …` |
| 3 убыточные сделки подряд | `Consecutive loss streak (…)` |
| Просадка ≥ `DRAWDOWN_FREEZE_THRESHOLD` (15%) | `Drawdown freeze: … Sells only until recovery.` |
| Просадка ≥ `MAX_DRAWDOWN_PCT` (15%) | `Max drawdown hit: …` |
| Просадка ≥ `SOFT_HALT_DRAWDOWN_PCT` (5%) | `Soft-halt active (drawdown …%); treated as hard block for indivisible assets` |

Числа — значения по умолчанию: поля `Config` в `src/config.py` и переменные окружения, с которыми торговый цикл создаёт `RiskManager` (`src/core/target_sniping/core.py:103-109`).

### Экстренная остановка (Telegram, только администраторы)

| Команда | Что делает (`src/telegram/control_bot/commands/control.py`) |
|---|---|
| `/stop_bot` | Останавливает цикл. Активные офферы на DMarket остаются — отменить вручную или через `/panic` |
| `/panic` | Останавливает цикл и отменяет все активные офферы |
| `/liquidate` | Продажа всего незаблокированного инвентаря после диалога подтверждения. `exclusive` продаются только отдельной кнопкой «Продать всё, включая ⭐»; предметы с неизвестной ценой покупки (личные) пропускаются всегда |

Без Telegram: `docker compose stop dmarket_bot` (SIGTERM, штатное завершение) или `systemctl stop` unit'а.

## Ключи и секреты

- `.env` не коммитится; права `chmod 600 .env`. Образец без секретов — `.env.example`.
- Ключи DMarket: `DMARKET_PUBLIC_KEY`, `DMARKET_SECRET_KEY` (`src/config.py:34-35`). Подпись запросов — Ed25519 через PyNaCl по точному URL запроса (`src/api/dmarket_api_client/core.py`).
- Хранилище секретов `src/utils/vault.py`: шифрование Fernet при заданном `ENCRYPTION_KEY`; без ключа — только память процесса, и при `DRY_RUN=false` ключ обязателен. Сгенерировать ключ:
  ```bash
  python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
  ```
- При утечке: перевыпустить ключи в настройках аккаунта DMarket, сменить `TELEGRAM_BOT_TOKEN` через @BotFather, заменить `.env`.

## Доступ к Telegram-панели

- Управлять ботом может только пользователь из `TELEGRAM_ADMIN_IDS` (через запятую; устаревшая `TELEGRAM_ADMIN_ID` тоже читается). Без них панель не запускается (`src/telegram/control_bot/state.py:51-74`); проверка доступа — `state.py:101`.
- Один токен — один процесс: второй polling-процесс с тем же токеном вызывает конфликт `getUpdates`. Если он держится 60 с, панель присылает предупреждение.

## HTTP-сервер здоровья

`src/utils/health_server.py`: выключен, пока не задан `HEALTH_PORT`; слушает `127.0.0.1`. Выставлять наружу (`HEALTH_HOST=0.0.0.0`) — только с `HEALTH_PASSWORD` (HTTP Basic Auth).

## Базы данных

- Только SQLite в `data/` (схема — `docs/DATABASE.md`), режим WAL (`src/db/sqlite_helpers.py:5`).
- Запросы параметризованы (`?`), без подстановки строк в SQL.
- Резервная копия: остановить бота и скопировать `data/*.db` вместе с `-wal`/`-shm`, либо `sqlite3 data/<db> ".backup <файл>"`.
- `virtual_inventory` не заполнять вручную (`AGENTS.md`).

## Ежедневная проверка при живой торговле

1. `/status` и `/daily`: баланс, PnL, отсутствие `Drawdown freeze`/`Soft-halt`.
2. Логи: всплески `401` (ключи или время — `/clock`) и `429` (лимиты запросов, `src/api/dmarket_api_client/rate_limiter.py`).
3. При непонятном поведении — `/stop_bot`, разбор, затем `/start_bot`.
