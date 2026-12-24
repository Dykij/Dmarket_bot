"""Tests for DMarket API client — rate limiter."""

from __future__ import annotations


import pytest

from src.api.dmarket_api_client.rate_limiter import TokenBucket, EndpointRateLimiter


class TestTokenBucket:

    def test_init(self):
        tb = TokenBucket(rate=10.0, capacity=20.0)
        assert tb.rate == 10.0
        assert tb.capacity == 20.0

    @pytest.mark.asyncio
    async def test_acquire_returns_delay(self):
        tb = TokenBucket(rate=10.0, capacity=5.0)
        delay = await tb.acquire()
        assert delay >= 0.0

    @pytest.mark.asyncio
    async def test_multiple_acquires(self):
        tb = TokenBucket(rate=10.0, capacity=2.0)
        d1 = await tb.acquire()
        d2 = await tb.acquire()
        assert d1 >= 0.0
        assert d2 >= 0.0


class TestEndpointRateLimiter:

    def test_init(self):
        erl = EndpointRateLimiter()
        assert erl is not None

    def test_status(self):
        erl = EndpointRateLimiter()
        status = erl.status()
        assert isinstance(status, dict)

    @pytest.mark.parametrize("margin", [0.3, 0.5, 0.7])
    async def test_one_second_never_exceeds_the_documented_limit(self, margin):
        """A full bucket plus a second of refill: 10 market, 6 last-sales, 20 all other methods."""
        erl = EndpointRateLimiter()
        erl._current_safety_margin = margin
        await erl._update_bucket_rates()
        documented = {"/marketplace-api/v2/offers": 10, "/trade-aggregator/v1/last-sales": 6, "/account/v1/balance": 20}
        for path, limit in documented.items():
            bucket = erl._get_bucket(path)
            assert bucket.rate == pytest.approx(limit * margin)
            assert 1 <= bucket.capacity <= limit - bucket.rate + 1e-9

    def test_methods_without_a_limit_of_their_own_share_one(self):
        """Help article "What are the rate limits for requests?": "Other methods" are cumulative."""
        erl = EndpointRateLimiter()
        shared = {
            id(erl._get_bucket(path))
            for path in (
                "/account/v1/balance",
                "/marketplace-api/v1/aggregated-prices",
                "/marketplace-api/v2/offers:batchCreate",
                "/marketplace-api/v2/offers:batchDelete",
                "/marketplace-api/v2/user/offers",
            )
        }
        assert shared == {id(erl._default_bucket)}
