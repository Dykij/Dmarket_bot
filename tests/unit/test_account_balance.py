"""Tests for account.py — balance response format handling."""

from __future__ import annotations

import time
from unittest.mock import AsyncMock, patch

import pytest

from src.api.dmarket_api_client.account import _AccountMixin


class FakeAccount(_AccountMixin):
    """Concrete stub for testing the mixin."""

    def __init__(self):
        self._cached_balance = None
        self._cached_balance_ts = 0.0


class TestGetRealBalance:

    @pytest.mark.asyncio
    async def test_legacy_usd_field(self):
        """Legacy API: returns {'usd': 4391} → $43.91."""
        account = FakeAccount()
        account.make_request = AsyncMock(return_value={"usd": 4391})

        with patch("src.api.dmarket_api_client.account.Config") as mock_cfg:
            mock_cfg.DRY_RUN = True
            result = await account.get_real_balance()

        assert result == 43.91

    @pytest.mark.asyncio
    async def test_new_balance_field(self):
        """New API: returns {'balance': 43.91} → $43.91."""
        account = FakeAccount()
        account.make_request = AsyncMock(return_value={"balance": 43.91})

        with patch("src.api.dmarket_api_client.account.Config") as mock_cfg:
            mock_cfg.DRY_RUN = True
            result = await account.get_real_balance()

        assert result == 43.91

    @pytest.mark.asyncio
    async def test_both_fields_usd_takes_precedence(self):
        """When both fields present, spec field 'usd' (cents) wins over legacy 'balance'."""
        account = FakeAccount()
        account.make_request = AsyncMock(return_value={"usd": "5000", "balance": 99.0})

        with patch("src.api.dmarket_api_client.account.Config") as mock_cfg:
            mock_cfg.DRY_RUN = True
            result = await account.get_real_balance()

        assert result == 50.0

    @pytest.mark.asyncio
    async def test_usd_and_withdrawable_logs_ratio(self):
        """Spec shape: usd/usdAvailableToWithdraw are cent strings; ratio is logged."""
        account = FakeAccount()
        account.make_request = AsyncMock(
            return_value={"usd": "4391", "usdAvailableToWithdraw": "1000"}
        )

        with (
            patch("src.api.dmarket_api_client.account.Config") as mock_cfg,
            patch("src.api.dmarket_api_client.account.logger") as mock_logger,
        ):
            mock_cfg.DRY_RUN = True
            result = await account.get_real_balance()

        assert result == 43.91
        msg = mock_logger.info.call_args[0][0]
        assert msg.startswith("OBSERVED (not used): usdAvailableToWithdraw=1000")
        assert "ratio=0.2277" in msg

    @pytest.mark.asyncio
    async def test_neither_field_raises(self):
        """An answer without a balance is an error, not a made-up balance."""
        account = FakeAccount()
        type(account)._cached_balance = None
        account.make_request = AsyncMock(return_value={})

        with patch("src.api.dmarket_api_client.account.Config") as mock_cfg:
            mock_cfg.DRY_RUN = True
            with pytest.raises(KeyError):
                await account.get_real_balance()

    @pytest.mark.asyncio
    async def test_api_failure_uses_cache(self):
        """On API failure, cached balance is returned if fresh."""
        account = FakeAccount()
        type(account)._cached_balance = 42.0
        type(account)._cached_balance_ts = time.monotonic()
        account.make_request = AsyncMock(side_effect=Exception("API down"))

        result = await account.get_real_balance()
        assert result == 42.0

    @pytest.mark.asyncio
    @pytest.mark.parametrize(("dry_run", "env", "expected"), [
        (True, "750", 750.0), (True, None, None), (False, "750", None),
    ])
    async def test_api_failure_without_cache(self, monkeypatch, dry_run, env, expected):
        """The paper balance is used only in DRY_RUN and only if the owner set it."""
        if env is None:
            monkeypatch.delenv("DRY_RUN_BALANCE_FALLBACK", raising=False)
        else:
            monkeypatch.setenv("DRY_RUN_BALANCE_FALLBACK", env)
        account = FakeAccount()
        type(account)._cached_balance = None
        type(account)._cached_balance_ts = 0.0
        account.make_request = AsyncMock(side_effect=Exception("API down"))

        with patch("src.api.dmarket_api_client.account.Config") as mock_cfg:
            mock_cfg.DRY_RUN = dry_run
            if expected is None:
                with pytest.raises(Exception, match="API down"):
                    await account.get_real_balance()
            else:
                assert await account.get_real_balance() == expected

    @pytest.mark.asyncio
    async def test_usd_available_to_withdraw_observed_only(self):
        """When usdAvailableToWithdraw is present, it is only logged, and balance is used."""
        account = FakeAccount()
        account.make_request = AsyncMock(return_value={"usdAvailableToWithdraw": 500, "balance": 100.0})

        with patch("src.api.dmarket_api_client.account.Config") as mock_cfg:
            mock_cfg.DRY_RUN = True
            result = await account.get_real_balance()

        assert result == 100.0
