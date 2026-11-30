---
name: calculate_target_metrics
description: 'Use when writing, reviewing or testing bot code that calculates fees, net margin or unit conversions: get_sell_fee_rate, get_total_fee_rate, FEE_RATE, WITHDRAWAL_FEE_RATE, get_customized_fees_all, cents_to_usd, usd_to_cents. Development only: no live API or trading actions. Trigger keywords: "get_total_fee_rate", "get_sell_fee_rate", "fee_utils.py", "WITHDRAWAL_FEE_RATE", "cents_to_usd", "net_margin_pct". Описывает код бота; живые запросы к API — только по фразе владельца.'
---
# calculate_target_metrics

> Статус: сверено с кодом на HEAD `818222a` (2026-11-30). Истина — код; при расхождении верь коду и сообщи владельцу.

## Где в коде
- Расчёт ставки комиссии: `get_sell_fee_rate` (приоритет: `bulk_fees`, `Config.FEE_RATE`, `VERIFIED_DMARKET_FEE_RATE = 0.05`) и `get_total_fee_rate` (`sell_fee + withdrawal_fee`) — `src/utils/fee_utils.py:28`, `src/utils/fee_utils.py:31`, `src/utils/fee_utils.py:77`
- Конфиг комиссий: `FEE_RATE` = `0.05` и `WITHDRAWAL_FEE_RATE` = `0.0` (обнулён в `25aad53`, торговля внутри DMarket) — `src/config.py:42`, `src/config.py:44`
- Факт проекта: комиссия продажи DMarket обычно 2% (до 10% у дешёвых/неликвидных, 1% у части предметов); бот закладывает 5% (`0.05`), источник этой цифры у DMarket не задокументирован.
- Получение пониженных комиссий: `get_low_fee_items` и `get_customized_fees_all` (`GET /exchange/v1/customized-fees`) — `src/api/dmarket_api_client/market.py:156`, `src/api/dmarket_api_client/market.py:194`
- Расчёт маржи в фильтре и ранжировании: `net_margin_pct = ((list_price - base_price) / base_price - total_fee_rate) * 100` (`src/core/target_sniping/filter.py:625`), `net_margin = (best_bid * (1.0 - fee_estimate) - best_ask) / best_ask` (`src/core/target_sniping/ranking.py:77`), `_min_list_price` (`src/core/target_sniping/resale_prod.py:38`)

## Тесты
- Тесты приоритета и фолбэков комиссий (`get_sell_fee_rate`, `get_total_fee_rate`) — `tests/unit/test_fee_utils.py:16`, `tests/unit/test_fee_utils.py:65`
- Тесты порога чистой маржи `TestNetMarginGate` — `tests/unit/test_net_margin_gate.py:10`
- Проверка `get_sell_fee_rate` и `get_total_fee_rate` для `0.05` — `tests/unit/test_f12_fee_schedule.py:158-159`

## Единицы цен
- Конвертация центов и долларов выполняется только через `cents_to_usd` (`float(cents) / 100.0`) и `usd_to_cents` (`int(round(usd * 100))`) — `src/utils/units.py:11`, `src/utils/units.py:16`

## Как использовать
- Использовать офлайн для проверки формул комиссий, `net_margin_pct` и конвертации центов/долларов в коде и тестах.
- Для P&L расчётов использовать `get_sell_fee_rate()` / `get_total_fee_rate()`, а не `Config.FEE_RATE` напрямую (`src/api/dmarket_api_client/AGENTS.md:20`).
- Скрипты, импортирующие код бота, запускать с `DMARKET_DATA_DIR` во временной папке до импортов и флагами `python -I -B`.

## Безопасность (обязательно)
- Не выполнять запрос к API DMarket самостоятельно. Живое чтение — только после фразы владельца «разрешаю: запрос к API DMarket <эндпоинт> (только чтение, лимит N)».
- Запись на сервер не выполнять никогда; `DRY_RUN=true` не снимать.
- `.env` не читать (использовать только `.env.example`).

## Ранее
- Прежняя версия навыка не содержала ни одной формулы, ссылки на `fee_utils.py`/`config.py`/`units.py` и описывала общие расчёты без привязки к коду.

## Не проверено
- Первоначальный источник ставки `VERIFIED_DMARKET_FEE_RATE = 0.05` в документации DMarket (живой запрос к `/exchange/v1/customized-fees` не выполнялся).
