# Rate Limits API Reference

**Сверено** со встроенной спецификацией v2.0.0 в `https://docs.dmarket.com/v1/swagger.html` (заголовок «DMarket trading API») 2026-11-30. `swagger.json` устарел — не использовать.

## Limits
Instead of a flat 10 req/s, DMarket applies different rate limits by endpoint.

Per `src/api/dmarket_api_client/rate_limiter.py` (`ENDPOINT_LIMITS`):
- `/marketplace-api/v1/fee`: 110.0 req/s (ключ в таблицах лимитов кода `src/api/dmarket_api_client/rate_limiter.py:96`, `src/api/dmarket_api_client/core.py:152`; пути нет в спецификации v2.0.0)
- `/marketplace-api/v2/offers`: 10.0 req/s
- `/marketplace-api/v1/aggregated-prices`: 10.0 req/s
- `/exchange/v1/customized-fees`: 6.0 req/s (`src/api/dmarket_api_client/rate_limiter.py:94`, `26f4843`)
- `/trade-aggregator/v1/last-sales`: 6.0 req/s
- Default for others: 20.0 req/s

The bot natively uses a safety margin (e.g., 50%) to avoid 429s.

See `docs/DMARKET_API_FULL_SPEC.md` for full field details.
