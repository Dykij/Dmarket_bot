"""Last buy gates of a candidate: profit after the fee, inventory limits, position size."""

from __future__ import annotations

import logging
from typing import Any

from src.config import Config
from src.core.target_sniping.validations import (
    compute_microstructure_scores,
    evaluate_fee_slippage_tod,
)
from src.db.price_history import price_db
from src.utils.fee_utils import get_sell_fee_rate, sale_time_after_lock

logger = logging.getLogger("SnipingBot")


class _BuyDecisionMixin:
    """Profit, limits and position size of one candidate."""

    # Set by SnipingLoop.__init__
    client: Any
    risk: Any

    async def _calculate_financial_viability(
        self,
        *,
        title: str,
        base_price: float,
        list_price: float,
        best_bid: float,
        best_ask: float,
        ask_count: int,
        bid_count: int,
        current_margin: float,
        saturation_counts: dict[str, int] | None,
        effective_balance: float | None,
        current_balance: float,
        is_sandbox: bool,
        trade_records: list[dict],
        vwap_signal_val: float,
        cvd_val: float,
        vpin_val: float,
        ms_result: Any,
        is_rare: bool = False,
    ) -> bool:
        if list_price < base_price * 1.02:
            if is_sandbox:
                price_db.log_decision(
                    title, "skip", "Market price below cost",
                    f"list={list_price:.2f} buy={base_price:.2f}",
                )
            return False

        # A reduced fee counts only if it is still valid when the item can be sold
        fee_rate = get_sell_fee_rate(title, list_price, sale_time_after_lock())
        total_fee_rate = fee_rate + Config.WITHDRAWAL_FEE_RATE
        # The fee is taken from the sale price, not from our buy price
        net_margin_pct = (list_price * (1 - total_fee_rate) / base_price - 1) * 100
        if net_margin_pct <= 0:
            details = f"list={list_price:.2f} buy={base_price:.2f} fee={fee_rate:.3f} net={net_margin_pct:.2f}%"
            logger.debug(f"[NET-MARGIN-GATE] {title}: {details} <= 0 — REJECTED")
            if is_sandbox:
                price_db.log_decision(title, "skip", "No profit after fee", details)
            return False

        # list_price may hold a premium for the float, stickers or demand, but the sale never asks
        # for it (resale_prod.py lists at the best bid): the bid alone must return the money.
        # A rare item is not listed by the bot at all, the owner sells it
        bid_fee = get_sell_fee_rate(title, best_bid, sale_time_after_lock()) + Config.WITHDRAWAL_FEE_RATE
        bid_net = best_bid * (1 - bid_fee)
        if bid_net <= base_price and not is_rare:
            if is_sandbox:
                price_db.log_decision(
                    title, "skip", "Loss at the best bid",
                    f"bid={best_bid:.2f} net={bid_net:.2f} buy={base_price:.2f}",
                )
            return False

        fee_result = evaluate_fee_slippage_tod(
            title=title,
            base_price=base_price,
            best_ask=best_ask,
            best_bid=best_bid,
            ask_count=ask_count,
            bid_count=bid_count,
            fee_rate=fee_rate,
            current_margin=current_margin,
            list_price=list_price,
            is_sandbox=is_sandbox,
        )
        if not fee_result["pass"]:
            return False

        if saturation_counts is not None:
            held_count = saturation_counts.get(title, 0)
        else:
            # Off the event loop: the full idle list is ~45 ms at 20k inventory rows (measured).
            open_rows = await price_db.run_in_thread(
                price_db.get_virtual_inventory, status="idle", only_unlocked=False
            )
            held_count = len([x for x in open_rows if x["hash_name"] == title])
        if held_count >= Config.MAX_SAME_ITEM_HOLDINGS:
            if is_sandbox:
                price_db.record_missed_opportunity(
                    title, base_price, list_price, f"Saturation Limit ({held_count})"
                )
            else:
                logger.debug(
                    f"[SATURATION] {title}: already holding {held_count} units, "
                    f"max={Config.MAX_SAME_ITEM_HOLDINGS}. Skipping."
                )
            return False

        if Config.LOCK_AWARE_CAP_ENABLED:
            _eff_bal = effective_balance or current_balance
            total_locked = price_db.get_virtual_inventory_locked_value()
            liquid_remaining = _eff_bal * Config.LOCK_AWARE_LIQUID_FRACTION
            if total_locked + base_price > liquid_remaining:
                if is_sandbox:
                    price_db.record_missed_opportunity(
                        title, base_price, list_price,
                        f"Lock-Aware Cap (locked=${total_locked:.2f} + "
                        f"${base_price:.2f} > ${liquid_remaining:.2f} liquid)"
                    )
                else:
                    logger.debug(
                        f"[LOCK-CAP] {title}: ${total_locked:.2f} locked + "
                        f"${base_price:.2f} exceeds ${liquid_remaining:.2f} liquid buffer. Skipping."
                    )
                return False

        if is_sandbox and base_price > current_balance:
            price_db.record_missed_opportunity(
                title, base_price, list_price, "Insufficient Balance"
            )

        if Config.STRICT_MICROSTRUCTURE_FILTERS:
            micro = compute_microstructure_scores(
                title=title,
                best_ask=best_ask,
                best_bid=best_bid,
                ask_count=ask_count,
                bid_count=bid_count,
                trade_records=trade_records,
                vwap_signal_val=vwap_signal_val,
                cvd_val=cvd_val,
                vpin_val=vpin_val,
                adverse_pass=ms_result.adverse_pass,
                vol_regime=ms_result.vol_regime,
                hawkes_activity=ms_result.hawkes_activity,
                bollinger_squeeze=ms_result.bollinger_squeeze,
                bollinger_pctb=ms_result.bollinger_pctb,
                dema_crossover=ms_result.dema_crossover,
                macd_signal_val=ms_result.macd_signal,
                hurst_exponent=ms_result.hurst_exponent,
                hmm_regime=ms_result.hmm_regime,
            )
            composite_score = micro["composite_score"]
            if composite_score < 0.2:
                if is_sandbox:
                    price_db.log_decision(
                        title, "skip", "Microstructure score too low",
                        f"composite={composite_score:.2f} < 0.2",
                    )
                return False

        return True

    async def _calculate_position_sizing(
        self,
        *,
        title: str,
        base_price: float,
        effective_balance: float | None,
        current_balance: float,
        dynamic_max_price: float | None,
    ) -> bool:
        # v14.4: Fractional Kelly position sizing
        # Kelly formula: f* = win_rate - (1 - win_rate) / win_loss_ratio
        # Half Kelly = 0.5 * f* (reduced drawdown, same growth direction)
        # v15.8: Bayesian win rate + EWMA volatility adjustment
        kelly_risk_pct = float(Config.MAX_POSITION_RISK_PCT)
        if Config.KELLY_ENABLED and hasattr(self, "risk") and self.risk is not None:
            try:
                risk_state = self.risk.get_state()
                wr = getattr(risk_state, "win_rate", 0.55) or 0.55
                wlr = getattr(risk_state, "win_loss_ratio", 1.5) or 1.5
                win_rate = max(0.30, min(0.80, wr))
                # 2026-12-14: no max(1.0, wlr) clamp — it overstated the payoff ratio and masked a
                # negative edge (the same clamp was already removed in adaptive_kelly_fraction, P1-7).
                win_loss_ratio = wlr

                # v15.8: Try Bayesian Kelly with EWMA volatility adjustment
                try:
                    from src.analysis.algo_pack.bayesian_stats import BetaDistribution
                    from src.analysis.algo_pack.ewma import adaptive_kelly_fraction

                    # Build Beta distribution from risk state
                    total_wins = getattr(risk_state, "total_wins", 0) or 0
                    total_losses = getattr(risk_state, "total_losses", 0) or 0
                    beta_dist = BetaDistribution(alpha=2.0 + total_wins, beta=2.0 + total_losses)

                    # Get price history for volatility estimation
                    price_hist = await price_db.run_in_thread(price_db.get_recent_prices, title, 7)
                    # get_recent_prices returns NEWEST FIRST (ORDER BY recorded_at DESC); adaptive_kelly_fraction (EWMA vol) expects oldest first (audit 2026-12-13)
                    prices = [p for p, _ in reversed(price_hist)] if price_hist else []

                    # Adaptive Kelly: Bayesian win rate + EWMA volatility
                    kelly_f = adaptive_kelly_fraction(
                        win_rate=beta_dist.mean,
                        win_loss_ratio=win_loss_ratio,
                        prices=prices,
                        base_fraction=float(Config.KELLY_FRACTION),
                    )
                    # 2026-12-14: Kelly <= 0 means no edge -> no position (0% risk -> the price
                    # check below rejects the buy); KELLY_FLOOR_PCT applies only to a positive Kelly.
                    kelly_risk_pct = (
                        max(float(Config.KELLY_FLOOR_PCT), kelly_f * 100.0) if kelly_f > 0 else 0.0
                    )
                except Exception:
                    # Fallback to standard Kelly (consistent with Bayesian path)
                    kelly_f = (
                        win_rate - (1.0 - win_rate) / win_loss_ratio if win_loss_ratio > 0 else 0.0
                    )
                    kelly_f = max(0.0, min(0.25, kelly_f))  # Clamp same as adaptive_kelly_fraction
                    kelly_risk_pct = (
                        max(
                            float(Config.KELLY_FLOOR_PCT),
                            kelly_f * 100.0 * float(Config.KELLY_FRACTION),
                        )
                        if kelly_f > 0
                        else 0.0
                    )

                # v17.7: Kelly + OFI integration — boost position size when OFI is positive
                # Higher OFI = stronger buyer momentum = higher confidence in trade
                if Config.OFI_KELLY_BOOST > 0:
                    ofi_val = 0.0
                    try:
                        from src.core.target_sniping.demand_strategy import _obi_ewma
                        ofi_val = _obi_ewma.get(title, 0.0)
                    except Exception:
                        pass
                    if ofi_val > 0:
                        ofi_boost = 1.0 + Config.OFI_KELLY_BOOST * min(ofi_val, 1.0)
                        kelly_risk_pct *= ofi_boost
                        logger.debug(f"[KELLY+OFI] {title}: OFI={ofi_val:+.2f} boost={ofi_boost:.2f}x")

                # Cap by the hard position limit and the dynamic item price cap
                kelly_risk_pct = min(kelly_risk_pct, float(Config.MAX_POSITION_RISK_PCT))
            except Exception as e:
                # Kelly sizing failed — use CONSERVATIVE fallback (half-cap)
                # to avoid over-sizing when risk state is unavailable.
                logger.warning(f"[KELLY] Risk state unavailable, using half-cap fallback: {e}")
                kelly_risk_pct = float(Config.MAX_POSITION_RISK_PCT) * 0.5
        max_risk_price = (effective_balance or current_balance) * (kelly_risk_pct / 100.0)
        max_risk_price = min(max_risk_price, dynamic_max_price or Config.MAX_SNIPING_PRICE_USD)
        if base_price > max_risk_price:
            return False
        return True
