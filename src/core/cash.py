"""Cash of the account as the bot counts it."""

from __future__ import annotations

from typing import Any

from src.config import Config
from src.db.price_history import price_db


async def with_simulated_trades(client: Any, balance: float) -> float:
    """The balance DMarket reported; in DRY_RUN the simulated buys and sales are added to it.

    The real balance does not move in DRY_RUN: every simulated buy raised the equity by its
    price and every simulated sale dropped it by the same amount, and that drop looked like a
    drawdown (43 -> 47 -> 43 = 8.5% >= soft halt 5%) and blocked all buys for good.
    """
    if Config.DRY_RUN and getattr(type(client), "BALANCE_IGNORES_SIMULATED_TRADES", False):
        return max(0.0, balance + await price_db.run_in_thread(price_db.get_simulated_cash_delta))
    return balance


async def get_account_cash(client: Any) -> float:
    """Cash in dollars, BALANCE_RESERVE_USD included; in DRY_RUN the simulated trades are counted.

    After a failed request it may rest on the last known balance; raises if get_real_balance does.
    """
    return await with_simulated_trades(client, float(await client.get_real_balance()))
