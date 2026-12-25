"""Sale money that DMarket holds: is it already inside the `usd` of the balance answer?

The documentation does not say. The answer also has `usdTradeProtected` (not in the spec), and the
way the two numbers move together tells it.
"""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass, replace
from typing import Any

from src.config import Config
from src.db.price_history import price_db

logger = logging.getLogger("SnipingBot")

_KEY = "held_money"
_TOLERANCE = 0.021  # 2 cents
_TEXT = {
    "inside": "входят в баланс DMarket",
    "outside": "не входят в баланс DMarket, бот прибавляет их к капиталу при расчёте просадки",
}


@dataclass(frozen=True)
class HeldMoney:
    verdict: str = ""  # "inside", "outside" or "" while unknown
    base: float | None = None  # the last fresh `usd` plus the price of every buy of the bot
    held: float | None = None  # None: the answer has no such field
    announced: str = ""

    def seen(self, base: float, held: float | None) -> HeldMoney:
        """The next fresh answer of DMarket."""
        verdict = self.verdict
        if held is not None and self.held is not None and self.base is not None:
            moved, change = held - self.held, base - self.base
            if abs(moved) > _TOLERANCE:
                if abs(change) <= _TOLERANCE:
                    # Money outside of `usd` goes the same way when its sale is reverted, so a fall
                    # alone does not overturn "outside". The next sale does, if that was wrong.
                    verdict = "outside" if moved > 0 else (verdict or "inside")
                elif abs(change - abs(moved)) <= _TOLERANCE:
                    verdict = "inside" if moved > 0 else "outside"
                # Anything else has another cause too and says nothing: a verdict stays
        return replace(self, verdict=verdict, base=round(base, 2), held=held)

    @property
    def outside(self) -> bool:
        """`usd` lacks the held money. DRY_RUN only looks: its equity stays as it was."""
        return self.verdict == "outside" and self.held is not None and not Config.DRY_RUN

    @property
    def extra(self) -> float:
        """To add to the equity for the drawdown. Never to the cash for buys."""
        return self.held if self.outside and self.held is not None else 0.0

    @property
    def unclear(self) -> bool:
        return not self.verdict and self.held is not None and self.held > _TOLERANCE


async def _load() -> HeldMoney:
    raw = await price_db.run_in_thread(price_db.get_state, _KEY)
    try:
        return HeldMoney(**json.loads(raw)) if raw else HeldMoney()
    except (TypeError, ValueError) as e:
        logger.warning(f"[HELD] saved state not read, starting anew: {type(e).__name__}: {e}")
        return HeldMoney()


async def watch_held_money(state: HeldMoney | None, usd: float, held: float | None) -> HeldMoney:
    """Compare a fresh balance answer with the one before, tell the owner about a new verdict."""
    before = state if state is not None else await _load()
    bought, _ = await price_db.run_in_thread(price_db.get_trade_totals)
    # With the buys added a buy between the two answers changes nothing
    after = before.seen(usd + bought, held)
    if after.verdict != before.verdict:
        logger.warning(f"[HELD] деньги, удержанные после продажи, {_TEXT[after.verdict]}")
    if after.announced != after.verdict and not Config.DRY_RUN:
        from src.telegram.notifier import notifier

        # Not accepted: try again at the next answer
        if await notifier.accept(f"ℹ️ Деньги, удержанные после продажи, {_TEXT[after.verdict]}.", severity="info"):
            after = replace(after, announced=after.verdict)
    if after != before:
        await price_db.run_in_thread(price_db.save_state, _KEY, json.dumps(asdict(after)))
    return after


async def account_equity(client: Any, cash: float) -> dict[str, float]:
    """price_db.get_total_equity for Telegram, with the held money that the balance lacks.

    `client` has just read the balance. If that came from its cache, the last saved sum is taken.
    """
    equity = await price_db.run_in_thread(price_db.get_total_equity, cash)
    state = await _load()
    answer = getattr(client, "last_balance", None)
    if answer is not None and answer[1] is not None:
        state = replace(state, held=answer[1])
    if state.outside:
        equity = {**equity, "available": cash, "total": equity["total"] + state.extra}
    return equity
