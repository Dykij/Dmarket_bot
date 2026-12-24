# Решение типичных проблем

Актуально на 2026-12-11. Запуск — `docs/QUICK_START.md`, развёртывание — `docs/deployment.md`, безопасность — `docs/SECURITY.md`.

## Docker

### Контейнер не запускается или unhealthy
```bash
docker compose logs dmarket_bot
curl -sf http://127.0.0.1:9091/healthz   # внутри контейнера: docker compose exec dmarket_bot curl -sf http://127.0.0.1:9091/healthz
```
Проверьте, что `.env` существует и заполнен, а `HEALTH_PORT` задан (в `docker-compose.yml` это `9091`). Без `HEALTH_PORT` сервер здоровья не стартует и healthcheck падает.

### `telegram_bot` не стартует
Сервис ждёт `service_healthy` у `dmarket_bot` (`docker-compose.yml`). Сначала добейтесь healthy у основного сервиса.

### Не хватает памяти
Лимиты в `docker-compose.yml`: 512M у `dmarket_bot`, 256M у `telegram_bot`. Поднимите `deploy.resources.limits.memory`.

## Установка

### `ModuleNotFoundError`
```bash
.venv/bin/pip install -r requirements.txt
```
Запускайте как модуль из корня репозитория: `.venv/bin/python -m src`.

## Telegram-панель

### Панель не запускается: «No valid admin IDs found»
Задайте `TELEGRAM_ADMIN_IDS` (числовые ID через запятую) или `TELEGRAM_ADMIN_ID` в `.env` (`src/telegram/control_bot/state.py:51-74`). В `.env.example` переменная есть с 2026-12-22; в старый `.env` добавьте её вручную.

### Бот не реагирует на кнопки
1. Ваш ID есть в `TELEGRAM_ADMIN_IDS`.
2. Токен жив (@BotFather → /mybots).
3. С этим токеном работает только один процесс: второй polling-процесс вызывает конфликт `getUpdates`.
4. Команда отправлена, пока панель была выключена: такие обновления отбрасываются при запуске, отправьте её ещё раз.

### `/status` показывает «Торговый цикл не работает»

Уже 10 минут нет успешного прохода; причина указана в той же строке. «DMarket не отдал цены» и «сбой связи» обычно проходят сами. «DMarket отказал в доступе» сам не пройдёт: проверьте ключи API в `.env` и перезапустите бота. «Ошибка в коде» сама не пройдёт: ищите `run_cycle failed` в логе. «Проход завис» — нажмите STOP, затем START.

### `/status` показывает CRASHED
Торговый цикл завершился с ошибкой, админам уже пришло сообщение с её текстом. Причина в логе панели; после исправления — `/start_bot`.

### Вместо жирного текста видны обычные строки
Telegram не принял разметку, и уведомление отправлено ещё раз простым текстом (`src/telegram/notifier.py`). В логе будет предупреждение с ответом Telegram.

## DMarket API

### 401 Unauthorized
1. Ключи `DMARKET_PUBLIC_KEY` / `DMARKET_SECRET_KEY` неверны или отозваны — перевыпустить в настройках аккаунта DMarket.
2. Расхождение времени: `/clock` показывает состояние синхронизации (`src/utils/clock_sync.py`).
3. Подпись строится по точному отправляемому URL (Ed25519, PyNaCl; `src/api/dmarket_api_client/core.py`). Ошибка в коде, меняющая URL после подписи, тоже даёт 401.

Тело ошибки DMarket приходит в виде `{"Code": …, "Message": …}`; клиент читает оба регистра ключей.

### Telegram: уведомления не приходят
Уведомления (`src/telegram/notifier.py`) уходят не чаще одного сообщения за окно (`THROTTLE_S`: info 60 с, warning 30 с, error 10 с, critical 1 с), остальные ждут в очереди.
- **Обрыв сети или HTTP 5xx:** сообщение возвращается в очередь и уходит через `TRANSIENT_RETRY_S` (30 с). Если Telegram принял сообщение, а ответ потерялся, оно может прийти дважды.
- **HTTP 429:** сообщение ждёт `parameters.retry_after`. Сбоем это не считается.
- **Circuit breaker:** после 5 сбоев подряд отправка останавливается на 5 минут, новые сообщения ждут в очереди.
- **Другой 4xx** (например, `chat not found`): сообщение отбрасывается, причина в логе. Проверьте `TELEGRAM_CHAT_ID`.
- **Что всё же теряется:** очередь хранится в памяти (не больше 200 сообщений на уровень важности) и пропадает при остановке процесса.

### Telegram: бот управления не отвечает
- Отвечает только в личном чате и только ID из `TELEGRAM_ADMIN_IDS`. В группах молчит: там баланс увидели бы все.
- Запущен без сети: ждёт Telegram с паузами от 2 до 60 с, в логе `Telegram is not reachable`. Команды, отправленные до запуска, не выполняются.
- «This press arrived too late»: нажатие продажи дошло с опозданием и не выполнено, повторите команду.
- «Another sale is already running»: `/liquidate`, `/sell` и SELL-TOP работают по одной.
- PANIC и STOP срабатывают, даже если Telegram не принимает сообщения. Итог PANIC есть в логе: `PANIC result`.
- `/shadow` отвечает, что данных нет: теневая торговля не подключена к торговому циклу. В меню команды нет.

### 429 Too Many Requests
Лимиты по эндпоинтам — `EndpointRateLimiter` (`src/api/dmarket_api_client/rate_limiter.py`); при 429 запросы замедляются автоматически. Если 429 частые — проверьте, не запущено ли два экземпляра бота с одними ключами.

## База данных

### Нет таблиц / пустая БД
Таблицы создаются при первом запуске в `data/`. Проверьте, что каталог существует и доступен пользователю процесса (в Docker — `bot`).

### `database is locked`
Базы работают в режиме WAL (`src/db/sqlite_helpers.py:5`). Блокировку обычно даёт второй процесс бота или внешний инструмент, держащий транзакцию открытой.

## Бот не покупает

Сначала убедитесь, что это не DRY_RUN (`/status`, режим SIMULATION / LIVE). Затем найдите причину в логах:

| В логе | Причина | Что делать |
|---|---|---|
| `Drawdown freeze: …% >= …%. Sells only until recovery.` | Просадка ≥ 15% | Бот только продаёт; покупки вернутся после восстановления |
| `Soft-halt active (drawdown …%)` | Просадка ≥ 5% | То же; порог — `SOFT_HALT_DRAWDOWN_PCT` |
| `Max drawdown hit: …` | Просадка ≥ `MAX_DRAWDOWN_PCT` | Разобрать убытки до перезапуска |
| `Daily loss limit hit: …` | Дневной убыток ≥ `MAX_DAILY_LOSS_USD` | Ждать следующего дня |
| `Consecutive loss streak (…)` | 3 убытка подряд | Разобрать сделки |
| `Insufficient balance: …` | Покупка больше баланса минус резерв $5 | Пополнить баланс |
| `[VELOCITY] …x < 0.5x. Skipping.` | Оборот капитала за неделю ниже `CAPITAL_VELOCITY_MIN` | Проверка выключена с 2026-12-17 (`CAPITAL_VELOCITY_ENABLED=False`); строка появится, только если её включить |
| `[LOCK-CAP] …` (уровень debug) | Под trade-lock больше `LOCK_AWARE_LIQUID_FRACTION` капитала | Ждать снятия lock |

Максимальная цена покупки: `max(MAX_SNIPING_PRICE_FLOOR, баланс × MAX_SNIPING_PRICE_BALANCE_FRACTION)` = `max($5, 10% баланса)`; если в окружении задан `MAX_SNIPING_PRICE_USD`, используется он; в любом случае не больше доступного баланса (`src/core/target_sniping/cycle_orchestrator.py:118-125`).

Пороги меняются только после полного бэктеста (`AGENTS.md`).
