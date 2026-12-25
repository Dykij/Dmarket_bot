"""Rarity and demand premiums on the market price of a candidate."""

from __future__ import annotations

import logging
from typing import Any

from src.config import Config
from src.core.target_sniping.item_utils import get_rarity_attributes

logger = logging.getLogger("SnipingBot")


class _ValueLayersMixin:
    """Price premiums: float, pattern, stickers, demand."""

    # Set by SnipingLoop and its pricing mixin
    stickers: Any
    is_dirty_bs: Any
    _calculate_float_premium: Any
    _calculate_pattern_premium: Any

    def _apply_float_and_dirty_premiums(self, title: str, list_price: float, attrs: dict, is_sandbox: bool) -> tuple[float, bool]:
        is_rare = False
        float_premium = 1.0
        if getattr(Config, "FLOAT_PREMIUM_ENABLED", False):
            float_premium = self._calculate_float_premium(attrs) if hasattr(self, "_calculate_float_premium") else 1.0
            if float_premium > 1.0:
                list_price = round(list_price * float_premium, 2)
                if is_sandbox:
                    logger.debug(f"[FLOAT] {title}: premium {float_premium:.2f}x → list=${list_price:.2f}")
                is_rare = float_premium >= 1.20

        if getattr(Config, "DIRTY_BS_ENABLED", False) and not is_rare:
            try:
                if hasattr(self, "is_dirty_bs") and self.is_dirty_bs(attrs):
                    list_price = round(list_price * 1.10, 2)
                    if is_sandbox:
                        logger.info(f"[DIRTY-BS] {title}: dirty BS premium 1.10x → list=${list_price:.2f}")
            except (ValueError, TypeError, AttributeError) as e:
                logger.debug(f"[DIRTY-BS] {title}: detection failed: {e}")
                
        return list_price, is_rare
    
    def _apply_demand_and_pattern_premiums(self, title: str, list_price: float, attrs: dict, is_sandbox: bool, is_rare: bool) -> tuple[float, bool]:
        if getattr(Config, "FILLER_TRACKING_ENABLED", False):
            try:
                from src.analytics.filler_tracker import get_filler_multiplier
                filler_mult = get_filler_multiplier(title)
                if filler_mult > 1.0:
                    list_price = round(list_price * filler_mult, 2)
                    if is_sandbox:
                        logger.debug(f"[FILLER] {title}: demand multiplier {filler_mult:.2f}x → list=${list_price:.2f}")
            except (ImportError, KeyError, TypeError) as e:
                logger.debug(f"[FILLER] {title}: lookup failed: {e}")

        pattern_premium = 1.0
        if getattr(Config, "PATTERN_PREMIUM_ENABLED", False):
            try:
                if hasattr(self, "_calculate_pattern_premium"):
                    pattern_premium = self._calculate_pattern_premium(attrs, title)
                    if pattern_premium > 1.0:
                        list_price = round(list_price * pattern_premium, 2)
                        if is_sandbox:
                            logger.info(
                                f"[PATTERN] {title}: premium {pattern_premium:.2f}x "
                                f"(phase={attrs.get('phase', '?')} seed={attrs.get('paintSeed', '?')}) "
                                f"→ list=${list_price:.2f}"
                            )
                        is_rare = True
            except (ValueError, TypeError, AttributeError) as e:
                logger.debug(f"[PATTERN] {title}: premium calc failed: {e}")
                
        return list_price, is_rare
    
    def _apply_sticker_modifiers(self, title: str, list_price: float, item_stickers: list, is_sandbox: bool, is_rare: bool) -> tuple[float, bool, bool]:
        should_reject = False
        if item_stickers and getattr(Config, "STICKER_COMBO_ENABLED", False):
            from src.core.target_sniping.sticker_cache import StickerPremiumCache
            _sticker_cache = StickerPremiumCache()
            if _sticker_cache.should_reject_by_stickers(item_stickers):
                if is_sandbox:
                    luxury_names = [s.get("name", "") for s in item_stickers if _sticker_cache._is_luxury_sticker(s.get("name", ""))]
                    logger.info(f"[STICKER-REJECT] {title}: luxury sticker detected: {luxury_names}")
                should_reject = True
                return list_price, is_rare, should_reject
                
        if item_stickers and hasattr(self, "stickers"):
            try:
                sticker_value = self.stickers.calculate_added_value(item_stickers)
                if sticker_value > 1.0:
                    list_price = round(list_price + sticker_value * 0.5, 2)
                    if is_sandbox:
                        logger.info(
                            f"[STICKER] {title}: value ${sticker_value:.2f} "
                            f"(applied 50% = ${sticker_value*0.5:.2f}) → list=${list_price:.2f}"
                        )
                if sticker_value > 2.0:
                    is_rare = True
                    if is_sandbox:
                        logger.info(f"[RARE] {title}: sticker value ${sticker_value:.2f} → exclusive keep")
            except (ValueError, TypeError, AttributeError) as e:
                logger.debug(f"[STICKER] {title}: value calc failed: {e}")
                
        return list_price, is_rare, should_reject
    
    def _apply_float_date_premium(self, title: str, list_price: float, attrs: dict, is_sandbox: bool, is_rare: bool) -> float:
        if getattr(Config, "FLOAT_DATE_ENABLED", False) and not is_rare:
            try:
                from src.core.target_sniping.pricing import _is_float_date
                float_str = attrs.get("floatPartValue", "")
                if float_str and _is_float_date(float(float_str)):
                    list_price = round(list_price * 1.08, 2)
                    if is_sandbox:
                        logger.info(f"[FLOAT-DATE] {title}: date float → 1.08x → list=${list_price:.2f}")
            except (ValueError, TypeError, ImportError) as e:
                logger.debug(f"[FLOAT-DATE] {title}: detection failed: {e}")
        return list_price
    
    def _apply_value_detection_layers(
        self,
        item: dict,
        title: str,
        list_price: float,
        is_sandbox: bool,
    ) -> tuple[float, bool] | None:
        """Apply value detection layers to list price and determine if rare. None = do not buy.

        list_price is in USD, an estimate for the purchase and its report: the sale ignores the premiums.
        is_rare=True marks the bought item exclusive: the bot never sells it by itself.
        """
        attrs = get_rarity_attributes(item)
        
        list_price, is_rare = self._apply_float_and_dirty_premiums(title, list_price, attrs, is_sandbox)
        list_price, is_rare = self._apply_demand_and_pattern_premiums(title, list_price, attrs, is_sandbox, is_rare)
        
        item_stickers = attrs["stickers"]
        list_price, is_rare, should_reject = self._apply_sticker_modifiers(title, list_price, item_stickers, is_sandbox, is_rare)
        if should_reject:
            return None
            
        list_price = self._apply_float_date_premium(title, list_price, attrs, is_sandbox, is_rare)
        
        return list_price, is_rare
