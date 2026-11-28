# DMarket API Client — Subsystem Knowledge

## Documentation Source of Truth
- **Архитектура:** Обязательно ознакомьтесь с `docs/ARCHITECTURE.md` для понимания потока данных.
- **Актуальная спецификация:** `https://docs.dmarket.com/v1/swagger.html`
  (HTML/Redoc, `__redoc_state`, версия API v2.0.0)
- **НЕ использовать:** ранее скачанный `swagger.json` — неполон,
  содержит устаревшие пути, НЕ включает v2-эндпоинты.
- Машиночитаемый JSON-spec для v2 публично не доступен (проверено
  2026-08-23). При необходимости парсить HTML Redoc.

## Endpoint Migration Map (по итогам аудита 2026-08-23)

| Текущий путь в коде              | Статус              | Целевой v2 путь                          |
|----------------------------------|---------------------|------------------------------------------|
| `/exchange/v1/user-inventory`    | `get_user_inventory` мигрирован на v2 (2026-11-21); `get_user_inventory_detailed` мигрирован на v2 (2026-11-27, sel5) | `/marketplace-api/v2/user/inventory`     |
| `/exchange/v1/user-offers`       | Устарел, мигрировать | `/marketplace-api/v2/user/offers`        |
| `/exchange/v1/market/buy`        | Единственный вариант | Нет v2 замены, оставить как есть         |
| `/exchange/v1/transactions`      | Недокументирован     | Замены нет, известный техдолг с риском   |
| `/marketplace-api/v2/offers`     | Актуальный           | + `batchCreate`, `batchUpdate`, `batchDelete` |

## Rate Limits (из документации v2.0.0)
- **Sign-in:** 20 RPM
- **Fee / Market items:** 2 RPS
- **Остальные эндпоинты:** 6 RPS (неавторизованные)
- **Авторизованные:** лимиты приходят в заголовках ответа
  (`X-RateLimit-Remaining`, `X-RateLimit-Reset`) — клиент их
  **не читает и не использует**. Известный техдолг.

## Известный техдолг
1. **429-обработка:** Клиент делает экспоненциальный retry на 429,
   но НЕ читает `Retry-After` заголовок (исправлено частично,
   но заголовки ответа всё ещё не парсятся).
2. **Cloudflare HTML:** При Cloudflare-challenge API может вернуть
   HTML вместо JSON. Клиент попытается `json()` → crash.
   Нужен content-type guard.
3. **`/exchange/v1/transactions`:** Используется в коде, но
   отсутствует в документации. Может сломаться без предупреждения.

## Правила для агентов
- Все P&L-расчёты **обязаны** использовать `fee_utils.get_sell_fee_rate()`,
  а не `Config.FEE_RATE` напрямую.
- При добавлении нового эндпоинта — сверить с Redoc (не со старым JSON).
- При изменении retry/backoff логики — проверить соответствие rate limits
  таблице выше.

- **Signing (rs2, 2026-11-28):** Rust signer `dmarket_parser_rs` removed; signing is PyNaCl Ed25519 only (`core.py` `_generate_signature`).

*Последнее обновление: 2026-11-28. Обновлять при каждом изменении в этой подсистеме.*
