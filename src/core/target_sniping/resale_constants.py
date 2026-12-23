"""
resale_constants.py — Shared constants for resale pipeline.

Extracted from resale.py to break the import cycle between
resale.py ↔ resale_prod.py at the architecture level.
"""

import os

from src.config import Config  # noqa: F401

LIST_BATCH_SIZE = int(os.getenv("SELL_BATCH_SIZE", "10"))
LIST_MIN_MARGIN_PCT = float(os.getenv("SELL_MIN_MARGIN_PCT", "3.0"))
LIST_PRICE_DISCOUNT = float(os.getenv("SELL_LIST_DISCOUNT", "0.01"))
REPRICE_DROP_PCT = float(os.getenv("SELL_REPRICE_DROP_PCT", "5.0"))
# Repricing stops where the sale would net less than buy price + this %, after the sell fee
REPRICE_MIN_NET_MARGIN_PCT = 1.0
# Stop-loss never asks for less than buy price - this %, after the sell fee (owner decision 2026-12-17)
STOP_LOSS_MAX_LOSS_PCT = 15.0
SELL_MAX_OPEN_LISTINGS = int(os.getenv("SELL_MAX_OPEN_LISTINGS", "50"))
LIST_RETRY_SECONDS = 3600  # pause before listing again an item DMarket refused to list
# A buy without an answer waits this long for its item; later a new copy is not the bot's purchase
PENDING_BUY_SECONDS = 24 * 3600
INVENTORY_SYNC_MAX_PAGES = int(os.getenv("INVENTORY_SYNC_MAX_PAGES", "5"))
