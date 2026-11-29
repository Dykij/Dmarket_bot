# src/telegram/control_bot/

## Назначение
Telegram-бот управления на `aiogram 3.x`: 19 команд, inline-клавиатуры, колбэки, мониторинг баланса/инвентаря/PnL, экстренный `/panic`, продажа `/sell_item` и ликвидация `/liquidate`.

## Ключевые файлы
- `src/telegram/control_bot/bot.py:create_bot` (строка 118), `main` (строка 148): сборка `Bot`/`Dispatcher` и запуск polling.
- `src/telegram/control_bot/lifecycle.py:set_commands` (строка 30), `on_startup` (строка 60): регистрация команд и стартовые проверки.
- `src/telegram/control_bot/state.py:BotState` (строка 107): состояние бота и блокировки.
- `src/telegram/control_bot/commands/control.py` (строки 37, 56, 365, 448): `/start_bot`, `/stop_bot`, `/panic`, `/liquidate`.
- `src/telegram/control_bot/commands/sell_item.py:execute_sell_item` (строка 165), `cmd_sell_item` (строка 179): продажа предмета с single-flight защитой.
- `src/telegram/control_bot/commands/views.py` (строки 53–276): `/balance`, `/status`, `/inventory`, `/profits`, `/portfolio`, `/daily`, `/analyze`, `/sell`, `/prices`, `/chart`, `/pnl`, `/shadow`.
- `src/telegram/control_bot/commands/lifecycle.py` (строки 28, 45, 78): `/start`, `/help`, `/settings`; `commands/test.py` (строка 44); `commands/utils.py` (строки 30, 48).
- `src/telegram/control_bot/callbacks.py` (строки 43–157), `callback_data.py` (13–35), `keyboards.py:65`, `formatters.py:19`, `error_handling.py:87`, `filters.py:18`, `resilience.py:26`.
- Связанный модуль: `src/telegram/notifier.py:_TelegramNotifier` (строка 50), `_cleanup_notifier` (строка 405).

## Инварианты
- Регистрация обработчиков — только через роутеры и декораторы (`@router.*` / `Command(...)`), при добавлении команды обновлять `set_commands` в `lifecycle.py:30`.
- Позиции с `exclusive=True` не выставляются автоматически, при продаже используется `execute_sell_item` (`sell_item.py:165`).
- Модуль `settings_fsm.py` удалён (`1dd9a19`) — не ссылаться на него.

## Недавние изменения
- `59ac46a` (2026-11-27): добавлена single-flight защита для `execute_sell_item` (`sell_item.py:165`).
- `3b9ed83` (2026-11-27): добавлен `commands/sell_item.py`, честный `/liquidate` (без `×0.95`) и учёт `exclusive` в `/sell`.
- `31d6acb` (2026-11-22): пагинация и чанкинг вывода `/panic`.
- `1dd9a19` (2026-09-16): Ранее: `settings_fsm.py` → удалён из `control_bot` без замены.

## Открытые задачи
- **B4-rest**: синхронные вызовы `price_db.` внутри `async def` в `commands/views.py:60-223` и `callbacks.py:75-157`.
- **B7**: `src/telegram/notifier.py:411` — `loop.create_task(notifier.close())` без сохранения ссылки на задачу.
- **B14**: `src/telegram/control_bot/lifecycle.py:105` — синхронный `os.path.exists` в `on_shutdown`.
- **N2**: возможная гонка между `/liquidate` (`commands/control.py:462`) и `/sell_item` (`commands/sell_item.py:165`), так как single-flight защищает только `sell_item`.

## Тесты
- `tests/unit/test_sel3_sell_paths.py`
- `tests/unit/test_telegram_control.py`
- `tests/unit/test_telegram_control_panic.py`
- `tests/unit/test_telegram_notifier.py`

Последнее обновление: 2026-11-29 (HEAD 913346c)
