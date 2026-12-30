"""
filter.py — Per-item candidate evaluation.

Mixin with the heavy filter loop (originally inline in run_cycle).
Mixed into `SnipingLoop` (see `core.py`).
"""

from __future__ import annotations

import logging
from typing import Any

from src.config import Config
from src.core.sandbox_scenarios import scenario_engine
from src.core.target_sniping.buy_decision import (
    _BuyDecisionMixin,
)
from src.core.target_sniping.item_utils import get_item_title, get_offer_attr_id

# P1-17: filter_evaluator.py removed (dead code, missing 15+ production filters)
from src.core.target_sniping.microstructure_pipeline import run_microstructure_pipeline
from src.core.target_sniping.validations import (
    check_bait_detection,
)
from src.core.target_sniping.value_layers import (
    _ValueLayersMixin,
)
from src.db.price_history import price_db
from src.risk.price_validator import (
    PriceValidationError,
    validate_volatility,
)
from src.utils.units import cents_to_usd, usd_to_cents

logger = logging.getLogger("SnipingBot")


class _FilterMixin(_BuyDecisionMixin, _ValueLayersMixin):  # P1-17: removed _FilterEvaluatorMixin inheritance (dead code)
    """Per-item candidate evaluation (filter loop)."""

    # These attributes are set on the instance by SnipingLoop.__init__
    client: Any  # DMarketAPIClient
    buy_budget: float
    liquidity: Any  # LiquidityManager
    _diag_cycle_id: int

    async def _skip_if_locked(self, item_id: str, title: str) -> bool: ...  # type: ignore[empty-body]
    def _calculate_float_premium(self, attrs: dict[str, Any]) -> float: ...  # type: ignore[empty-body]
    @staticmethod
    def is_dirty_bs(attrs: dict[str, Any]) -> bool: ...  # type: ignore[empty-body]

    async def _extract_and_validate_base_data(self, item: dict) -> tuple[str, str, int, float] | None:
        """Returns (title, offer id, price in cents, price in dollars).

        None = do not buy: broken data, an offer already bought, a locked asset or a price below
        MIN_PRICE_USD.
        """
        title = get_item_title(item)
        # v2 uses "offerId"/"priceCents", v1 uses "itemId"/"price.USD"
        item_id = item.get("offerId", "") or item.get("itemId", "")
        base_price_cents = int(
            item.get("priceCents", 0)
            or item.get("price", {}).get("USD", 0)
        )
        base_price = cents_to_usd(base_price_cents)

        if not title or not item_id or base_price <= 0:
            return None

        if await price_db.run_in_thread(price_db.has_target_been_placed, item_id):
            return None

        # v12.2 Phase 2.1: Skip if asset is reverted or trade_protected
        if await self._skip_if_locked(item_id, title):
            return None

        if base_price < Config.MIN_PRICE_USD:
            return None

        return title, item_id, base_price_cents, base_price

    def _passes_hard_filters(
        self,
        title: str,
        base_price: float,
        current_balance: float,
        effective_balance: float | None,
        dynamic_max_price: float | None,
        game_id: str,
        current_equity: float | None = None,
    ) -> bool:
        """True = passed (in _check_advanced_market_risks True means skip). Amounts are in USD.

        current_equity is cash with the reserve plus inventory, for the drawdown check;
        None = the legacy check on current_balance.
        """
        # --- v14.0 Bait/Spoof Detection ---
        bait_result = check_bait_detection(title, base_price)
        if not bait_result["pass"]:
            return False

        if base_price > self.buy_budget or base_price > current_balance:
            return False

        # v14.4: Dynamic snipe price cap (Half Kelly based on effective balance)
        # Balances $43 → max $5.00 floor. $500 → max $50. $2000 → max $200.
        _dyn_max = dynamic_max_price or Config.MAX_SNIPING_PRICE_USD
        if base_price > _dyn_max:
            if Config.DRY_RUN:
                price_db.log_decision(
                    title,
                    "skip",
                    "Above balance-aware cap",
                    f"${base_price:.2f} > ${_dyn_max:.2f} "
                    f"(eff_balance={effective_balance or current_balance:.2f})",
                )
            return False

        # v14.9: Drawdown freeze + daily loss gate (pre-trade risk check)
        # This is the CRITICAL safety gate: blocks buys during drawdown freeze,
        # daily loss limit, consecutive loss streak, and pump-blacklist.
        if hasattr(self, "risk") and self.risk is not None:
            # Drawdown from total equity (cash + inventory) when known; spendable cash is
            # already net of BALANCE_RESERVE_USD, so the gate must not subtract it again.
            # current_equity None -> legacy call (equity = cash, gate subtracts reserve).
            _spendable: float | None = None
            if current_equity is not None:
                _spendable = (
                    effective_balance if effective_balance is not None
                    else max(0.0, current_balance - Config.BALANCE_RESERVE_USD)
                )
            risk_check = self.risk.pre_trade_check(
                proposed_size_usd=base_price,
                current_equity_usd=current_equity if current_equity is not None else current_balance,
                game_id=game_id,
                item_title=title,
                available_cash_usd=_spendable,
            )
            if not risk_check.allowed:
                if Config.DRY_RUN:
                    price_db.log_decision(
                        title, "skip", "Risk blocked",
                        risk_check.reason,
                    )
                return False

        return True
    def _check_advanced_market_risks(
            self, title: str, _early_history: list, early_prices: list
        ) -> bool:
        """
        v12.2 Phase 2.4/2.3, v15.9: Advanced market risk checks
        (liquidity, wash trading, volatility). Returns True if the
        candidate should be skipped due to a detected risk.
        """
        # v12.2 Phase 2.4: Multi-level liquidity verification
        if Config.USE_LIQUIDITY_FILTER:
            liquidity = price_db.get_liquidity_metrics(title)
            if not liquidity["is_liquid"]:
                if Config.DRY_RUN:
                    price_db.log_decision(
                        title,
                        "skip",
                        "Low liquidity",
                        f"{liquidity['reason']} (sales={liquidity['total_sales']})",
                    )
                return True

        # v12.2 Phase 2.3: Wash trading detection (trimmed mean)
        if (
            Config.WASH_TRADING_DETECTION
            and not price_db.detect_wash_trading(
                title,
                days=14,
                boost_pct=Config.TRIMMED_MEAN_BOOST_PCT,
                max_outliers=Config.TRIMMED_MEAN_MAX_OUTLIERS,
            )
        ):
            if Config.DRY_RUN:
                price_db.log_decision(
                    title,
                    "skip",
                    "Wash trading detected",
                    "Raw mean >> trimmed mean — price inflated by anomalies",
                )
            return True

        # v15.9: Reuse early price history fetch (avoid duplicate DB call)
        if early_prices:
            try:
                validate_volatility(early_prices)
            except PriceValidationError:
                return True

        return False
    
    async def _evaluate_edge_strategies(
            self,
            has_intra_spread: bool,
            game_id: str,
            title: str,
            base_price: float,
            is_sandbox: bool,
            agg_prices: dict,
            best_bid: float,
        ) -> tuple[bool, float, bool]:
        """
        v14.8.1/v17.0: DMarket-internal underpriced check + demand-based
        strategy. Returns (has_dmarket_underpriced, dm_underpriced_ref,
        has_demand_opportunity).
        """
        has_dmarket_underpriced = False
        dm_underpriced_ref = 0.0
        if not has_intra_spread:
            try:
                from src.core.target_sniping.underpriced import is_dmarket_underpriced
                up = await is_dmarket_underpriced(self.client, game_id, title, base_price)
                if up.get("underpriced"):
                    has_dmarket_underpriced = True
                    dm_underpriced_ref = up.get("reference_price", 0.0)
                    if is_sandbox:
                        price_db.log_decision(
                            title, "pass", "DMarket underpriced vs sales",
                            f"base={base_price:.2f} ref={dm_underpriced_ref:.2f} margin={up.get('margin_pct', 0):.1f}%"
                        )
            except Exception as e:
                logger.debug(f"DMarket underpriced check failed for {title}: {e}")

        has_demand_opportunity = False
        if Config.DEMAND_STRATEGY_ENABLED and not (has_intra_spread or has_dmarket_underpriced):
            try:
                from src.core.target_sniping.demand_strategy import calculate_demand_score
                agg_data = agg_prices.get(title, {})
                if agg_data:
                    ask_count = agg_data.get("ask_count", 0) or 0
                    bid_count = agg_data.get("bid_count", 0) or 0
                    ds = calculate_demand_score(title, base_price, best_bid, ask_count, bid_count)
                    if ds["score"] > 0:
                        has_demand_opportunity = True
                        if is_sandbox:
                            price_db.log_decision(
                                title, "pass", "Demand opportunity",
                                f"score={ds['score']:.0f} {ds['reason']}"
                            )
            except Exception as e:
                logger.debug(f"Demand strategy check failed for {title}: {e}")

        return has_dmarket_underpriced, dm_underpriced_ref, has_demand_opportunity
    

    async def _evaluate_candidate(
        self,
        *,
        item: dict[str, Any],
        game_id: str,
        agg_prices: dict[str, dict[str, Any]],
        current_balance: float,
        current_margin: float,
        saturation_counts: dict[str, int] | None = None,
        effective_balance: float | None = None,
        dynamic_max_price: float | None = None,
        current_equity: float | None = None,
    ) -> dict[str, Any] | None:
        """
        Evaluate a single market item and return a buy payload, or None.

        Returns a dict {buy_offer, title, item_id, base_price, list_price,
        best_bid, best_ask} if the item passes all filters; None otherwise.

        agg_prices: DMarket aggregated prices (best_bid, best_ask, counts) in dollars;
        a title missing there is never bought.
        buy_offer.price.amount is a string in cents, every other price is in dollars.
        """

        base_data = await self._extract_and_validate_base_data(item)
        if not base_data:
            return None
        title, item_id, base_price_cents, base_price = base_data

        if not self._passes_hard_filters(
            title=title,
            base_price=base_price,
            current_balance=current_balance,
            effective_balance=effective_balance,
            dynamic_max_price=dynamic_max_price,
            game_id=game_id,
            current_equity=current_equity,
        ):
            return None

        # v14.4: Fractional Kelly position sizing
        if not await self._calculate_position_sizing(
            title=title,
            base_price=base_price,
            effective_balance=effective_balance,
            current_balance=current_balance,
            dynamic_max_price=dynamic_max_price,
        ):
            return None

        # Per-cycle diag (one log per cycle)
        if not hasattr(self, "_diag_cycle_id") or self._diag_cycle_id != getattr(self, "_cur_cycle", -1):
            self._diag_cycle_id = getattr(self, "_cur_cycle", -1)
            agg_keys = list(agg_prices.keys())[:3] if agg_prices else []
            logger.info(
                f"[DIAG] item={title!r} base=${base_price:.2f} | "
                f"agg_titles={len(agg_prices)} (sample={agg_keys})"
            )

        # --- Strategy A: bid-ask spread analysis (needed by cross-market threshold) ---
        agg = agg_prices.get(title, {})
        best_bid = float(agg.get("best_bid") or 0.0)
        best_ask = float(agg.get("best_ask") or 0.0)
        ask_count = int(agg.get("ask_count") or 0)
        bid_count = int(agg.get("bid_count") or 0)

        # P1-16: Cheap guards BEFORE expensive microstructure pipeline
        if best_ask <= 0 or best_bid <= 0:
            return None
        if ask_count < 1 or bid_count < 1:
            return None  # No real demand
        if (ask_count + bid_count) < Config.MIN_BID_ASK_COUNT:
            return None

        # --- v15.7: Microstructure pipeline (extracted from inline checks) ---
        # v15.9: Fetch price_history early for Hawkes, Bollinger, DEMA, MACD, Hurst
        _early_history = await price_db.run_in_thread(price_db.get_recent_prices, title, 14)
        # get_recent_prices returns NEWEST FIRST (ORDER BY recorded_at DESC); Bollinger/DEMA/MACD/HMM/Hurst expects oldest first (audit 2026-12-13)
        _early_prices = [p for p, _ in reversed(_early_history)] if _early_history else []
        ms_result = run_microstructure_pipeline(
            title=title,
            base_price=base_price,
            best_ask=best_ask,
            best_bid=best_bid,
            ask_count=ask_count,
            bid_count=bid_count,
            sales_cache=getattr(self, '_sales_cache', None),
            price_history=_early_prices if _early_prices else None,
        )
        if not ms_result.passed:
            if Config.DRY_RUN:
                price_db.log_decision(title, "skip", "Microstructure", ms_result.reason)
            return None
        vwap_signal_val = ms_result.vwap_signal
        cvd_val = ms_result.cvd
        vpin_val = ms_result.vpin
        trade_records = ms_result.trade_records

        if not self.liquidity.can_spend(base_price, game_id, current_balance):
            return None

        # Off the event loop: these reads wait for _db_lock while DB maintenance runs
        if await price_db.run_in_thread(price_db.is_crashing, title):
            return None
        if await price_db.run_in_thread(
            self._check_advanced_market_risks, title, _early_history, _early_prices
        ):
            return None

        # P1-16: Cheap guards moved before microstructure pipeline (see line 249)

        # v14.6: Seasonal timing — dynamically adjust spread threshold
        effective_min_spread = Config.INTRA_MIN_SPREAD_PCT
        if Config.SEASONAL_TIMING_ENABLED:
            try:
                from src.analysis.seasonal import get_timing_multiplier
                timing_mult = get_timing_multiplier()
                effective_min_spread *= timing_mult
            except Exception:
                logger.debug("Optional feature unavailable: seasonal timing", exc_info=True)

        # Reference price from DMarket aggregated data (oracle removed).
        is_sandbox = Config.DRY_RUN
        cs_price = (agg_prices or {}).get(title, {}).get("best_ask", 0.0)
        if is_sandbox and cs_price > 0:
            cs_price *= scenario_engine.get_price_modifier()

        # Spread / opportunity gate.
        # Intra-DMarket spread arbitrage is rare because bid < ask on normal
        # markets. Also allow cross-market underpriced items: DMarket ask is
        # cheaper than the aggregated best_ask, so we can buy on DMarket and
        # resell at the DMarket reference price.
        has_intra_spread = best_bid > best_ask * (1 + effective_min_spread / 100.0)
        from src.utils.fee_utils import get_total_fee_rate, sale_time_after_lock
        required_margin = get_total_fee_rate(title, best_bid, sale_time_after_lock()) + (
            Config.MIN_SPREAD_PCT / 100.0
        )
        has_dmarket_underpriced, dm_underpriced_ref, has_demand_opportunity = await self._evaluate_edge_strategies(
                    has_intra_spread, game_id, title, base_price, is_sandbox, agg_prices, best_bid
                )

        if not (has_intra_spread or has_dmarket_underpriced or has_demand_opportunity):
            if is_sandbox:
                price_db.log_decision(
                    title,
                    "skip",
                    "No spread or cross-market edge",
                    f"bid={best_bid:.2f} ask={best_ask:.2f} "
                    f"dm_ask={base_price:.2f} cs_ask={cs_price:.2f} "
                    f"need_margin={required_margin:.1%}",
                )
            return None

        # DMarket reference: ensure aggregated best_ask is not way below our buy
        # (this would mean the item is genuinely overvalued on DMarket)
        if cs_price > 0 and base_price > cs_price * 1.5:
            # DMarket price is 50%+ above aggregated best_ask — likely overpriced, skip
            if is_sandbox:
                price_db.log_decision(
                    title,
                    "skip",
                    "DMarket price >50% above aggregated best_ask",
                    f"DM=${base_price} best_ask=${cs_price}",
                )
            return None

        # Calculate list price from DMarket best_bid. Premiums multiply the market price of an
        # ordinary item, never our own cost: the seller has already priced the rarity into it.
        market_price = round(best_bid - Config.INTRA_LIST_DISCOUNT, 2)
        value_result = self._apply_value_detection_layers(item, title, market_price, is_sandbox)
        if value_result is None:
            return None
        # 2026-12-16: list_price is what the market pays. It used to be raised to
        # base_price * (1 + margin), so the profit checks below compared our cost with itself
        # and passed a $14.00 buy of an item whose best bid was $11.20.
        list_price, is_rare = value_result

        if not await self._calculate_financial_viability(
            title=title,
            base_price=base_price,
            list_price=list_price,
            best_bid=best_bid,
            best_ask=best_ask,
            ask_count=ask_count,
            bid_count=bid_count,
            current_margin=current_margin,
            saturation_counts=saturation_counts,
            effective_balance=effective_balance,
            current_balance=current_balance,
            is_sandbox=is_sandbox,
            trade_records=trade_records,
            vwap_signal_val=vwap_signal_val,
            cvd_val=cvd_val,
            vpin_val=vpin_val,
            ms_result=ms_result,
            is_rare=is_rare,
        ):
            return None

        # --- Decide: instant buy vs target ---
        # For intra-spread strategy, we typically instant-buy
        # (the spread exists right now, may not in 5 minutes)
        buy_offer = {
            "offerId": item_id,
            "price": {"amount": str(usd_to_cents(base_price)), "currency": "USD"},
        }
        return {
            "buy_offer": buy_offer,
            "title": title,
            "item_id": item_id,
            "offer_attr_id": get_offer_attr_id(item),
            "base_price": base_price,
            "list_price": list_price,
            "best_bid": best_bid,
            "best_ask": best_ask,
            "strategy": (
                "demand" if has_demand_opportunity
                else ("dmarket_underpriced" if has_dmarket_underpriced
                else "intra_spread")
            ),
            "target_platform": "dmarket",
            "dm_underpriced_ref": dm_underpriced_ref,
            "is_rare": is_rare,
        }
