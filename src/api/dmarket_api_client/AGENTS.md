# DMarket API Client — Subsystem Knowledge

## Назначение
`src/api/dmarket_api_client/` — асинхронный HTTP-клиент Trading API v2 (подпись PyNaCl Ed25519, токен-бакет лимиты, retry/backoff, разбор ответов).

## Ключевые файлы
- `src/api/dmarket_api_client/core.py:133` (`DMarketAPIClient`), `:342` (`_generate_signature` через `SigningKey`), `:424` (`DMarketResponseError`)
- `src/api/dmarket_api_client/account.py:45` (`_AccountMixin`), `:66` (`/account/v1/balance`), `:136,178` (`GET /marketplace-api/v2/user/inventory`)
- `src/api/dmarket_api_client/market.py:18` (`_MarketMixin`), `:69` (`POST /marketplace-api/v1/aggregated-prices`), `:167,200` (`GET /exchange/v1/customized-fees`)
- `src/api/dmarket_api_client/offers.py:14` (`_OffersMixin`), `:34,212` (`GET /marketplace-api/v2/user/offers`), `:74,95,109` (`v2/offers:batch*`)
- `src/api/dmarket_api_client/targets.py:16` (`_TargetsMixin`), `:80` (`PATCH /exchange/v1/offers-buy`), `:42,52,93` (`v1/user-targets*`)
- `src/api/dmarket_api_client/rate_limiter.py:80` (`EndpointRateLimiter`, `SAFETY_MARGIN = 0.5`, адаптивно `0.3–0.7`)
- `src/api/dmarket_api_client/fees.py:29` (`_FeesMixin`), `backoff.py:43` (`CircuitBreaker`), `exceptions.py:18` (`DMarketResponseError`)

## Инварианты
- Источник истины для API: `https://docs.dmarket.com/v1/swagger.html` (Redoc v2.0.0; старый JSON не использовать).
- Подпись PyNaCl (`SigningKey`, `core.py:342`) на точном `yarl.URL(url, encoded=True)`: скобки не вырезать, `params=` в `session.request` не передавать (`080bc78`, `0dc6884`).
- Ключ эндпоинта в `rate_limiter.py:90-98` и `core.py:146-153` должен точно совпадать с путём запроса (`26f4843`).
- Единицы цен различаются по эндпоинтам; конвертация только через `cents_to_usd` / `usd_to_cents` (`src/utils/units.py:11,16`).
- Для P&L расчётов использовать `get_sell_fee_rate()` (`src/utils/fee_utils.py:31`), а не `Config.FEE_RATE` напрямую.

## Недавние изменения
- **Ранее:** нативный signer `Cargo.toml`/`lib.rs` → удалено без замены в `7f2bc37` (2026-11-28); подпись только PyNaCl (`3a1174d`).
- **Ранее:** `market.py` без `offset`-пагинации и старый ключ лимитера → заменено на `get_customized_fees_all` (`market.py:194`) и ключ `/exchange/v1/customized-fees` (`rate_limiter.py:94`) в `26f4843` (2026-11-28).
- **Ранее:** `get_user_inventory_detailed` на v1 (404) → заменено на `GET /marketplace-api/v2/user/inventory` (`account.py:178`) в `08867f7` (2026-11-27); `tradable=False` отделён от `trade_protected` в `7fdcd1f` (2026-11-27).
- `080bc78` (2026-11-25), `ffba51b` (2026-11-25), `e2d22db` (2026-11-25): сохранение скобок в URL, разбор `dm_code`/`dm_message`, единичное ожидание на HTTP 429; `09c6621` (2026-11-24): перевод центы/доллары.

## Открытые задачи
- **B10:** `src/api/dmarket_api_client/core.py:165` (`_rate_limit_delay`: по скану bug0 — мёртвый, замер rs1 учитывал его как действующий; не проверено) и пересечение логики задержек в `core.py:175-180` / `backoff.py:76`.
- **B11–B13:** статические эвристики/дефолт комиссий в `src/api/dmarket_api_client/fees.py:19-76` (`fee_schedule` не подключён к решениям до бэктеста).
- Техдолг: защита от HTML-ответов Cloudflare до `.json()`.

## Тесты
- `tests/unit/test_f12_fee_schedule.py`, `tests/unit/test_sel5_inventory_v2.py`, `tests/unit/test_signing_parens.py`, `tests/unit/test_retry_wait_429.py`, `tests/unit/test_api_error_body.py`, `tests/unit/test_units_call_sites.py`, `tests/unit/test_rs2_no_rust.py`, `tests/unit/test_client_contract.py`.

Последнее обновление: 2026-11-29 (HEAD 913346c)
