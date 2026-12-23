# Развёртывание

Актуально на 2026-12-23. **Запуск на сервере по шагам — `docs/VPS.md`** (`docker-compose.vps.yml`, одна панель). Быстрый старт и переменные окружения — `docs/QUICK_START.md`.

Деплой на продовый сервер выполняет только владелец. `DRY_RUN` остаётся `true`, пока владелец явно не решит иначе (`AGENTS.md`).

## Docker

Не включайте торговлю в панели (START, `/start_bot`), если работает сервис `dmarket_bot`: у панели свой торговый цикл, и на одном аккаунте их станет два. `/stop_bot` и `/panic` останавливают только цикл панели.

Образ (`Dockerfile`): двухстадийная сборка на `python:3.13-slim`, пользователь `bot`, init `tini`, `STOPSIGNAL SIGTERM`, `CMD ["python", "-m", "src"]`, `HEALTHCHECK` через `curl -sf http://127.0.0.1:9091/healthz`.

Сервисы (`docker-compose.yml`):

| Сервис | Контейнер | Запуск | Память (limit / reservation) | Healthcheck |
|---|---|---|---|---|
| `dmarket_bot` | `dmarket_bot` | `python -m src`, `HEALTH_PORT=9091` | 512M / 128M | `curl -sf http://127.0.0.1:9091/healthz` |
| `telegram_bot` (profile `telegram`) | `dmarket_telegram` | `python -m src.telegram.control_bot` | 256M / 64M | ждёт `service_healthy` у `dmarket_bot` |

Оба сервиса читают `.env`, монтируют `./data:/app/data` и `./logs:/app/logs`, сеть `dmarket_net`.

```bash
docker compose build
docker compose up -d
docker compose --profile telegram up -d
docker compose logs -f dmarket_bot
docker compose down          # SIGTERM → бот закрывает цикл штатно
```

## Без Docker (systemd)

```ini
[Unit]
Description=DMarket bot
After=network-online.target

[Service]
User=bot
WorkingDirectory=/home/bot/Dmarket_bot
EnvironmentFile=/home/bot/Dmarket_bot/.env
ExecStart=/home/bot/Dmarket_bot/.venv/bin/python -m src
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
```

Telegram-панель — отдельный unit с `ExecStart=… -m src.telegram.control_bot`.

## Мониторинг

- HTTP-сервер здоровья (`src/utils/health_server.py`): `/healthz`, `/readyz`, `/metrics`. Включается только при заданном `HEALTH_PORT`, слушает `127.0.0.1` (переопределяется `HEALTH_HOST`). Если задан `HEALTH_PASSWORD`, требуется HTTP Basic Auth (`HEALTH_USERNAME`/`HEALTH_PASSWORD`). `/readyz` отвечает 503, пока покупки остановлены (причина — `halts.reason`).
- Остановка покупок по риску: одно сообщение в Telegram в начале и одно в конце. Причина видна в `/status` и в ежедневной сводке (`SnipingLoop.buy_halt`); там же показаны исчерпанные лимиты (дневные траты, мало денег, полный инвентарь), сообщений о них нет.
- Отчёты об ошибках в Telegram: `TELEGRAM_BOT_TOKEN` + `TELEGRAM_CHAT_ID` (`src/risk/error_reporter.py:271-272`).
- Команды `/status`, `/daily`, `/pnl` в Telegram-панели.

## Перед включением реальной торговли (решение владельца)

1. Полный `pytest tests/` зелёный на деплоимом коммите.
2. Пороги и формулы не менялись без полного бэктеста.
3. Задан `ENCRYPTION_KEY`; `.env` с правами `600`, не в git.
4. `DRY_RUN=false` и `ENVIRONMENT=production` — оба, иначе бот вернёт DRY_RUN (`src/utils/live_guard.py`). Проверку выполняют оба входа: `python -m src` и панель. В `docker-compose.vps.yml` `DRY_RUN` закреплён как `true`.
5. Проверен путь экстренной остановки: `/stop_bot`, `/panic` (`docs/SECURITY.md`).
6. База новая: `DMARKET_DATA_DIR` указывает на пустую папку. Покупки, сделанные в симуляции, иначе считаются капиталом и занимают лимит предметов.
