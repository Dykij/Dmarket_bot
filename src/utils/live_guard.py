"""Live-trading guard shared by both entry points: `python -m src` and the Telegram panel."""

import logging
import os

from src.config import Config

logger = logging.getLogger(__name__)


def force_dry_run_outside_production() -> bool:
    """Force DRY_RUN=true unless ENVIRONMENT is production.

    Called from both entry points (`python -m src` and the Telegram panel), so real
    trading needs ENVIRONMENT=production in either of them. Returns True if it forced dry-run.
    """
    if not Config.DRY_RUN and os.getenv("ENVIRONMENT", "").strip().lower() != "production":
        logger.warning(
            "DRY_RUN=false, but ENVIRONMENT is not production. Forcing DRY_RUN=true. "
            "Set ENVIRONMENT=production to allow live trading."
        )
        os.environ["DRY_RUN"] = "true"
        Config.DRY_RUN = True
        return True
    return False
