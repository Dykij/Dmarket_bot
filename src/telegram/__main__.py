"""Start of the control panel for scripts/start_telegram_bot.sh: `python -m src.telegram`.

`python -m src.telegram.control_bot` imports the whole package, with the database, before its
__main__ sets up logging, so an error of that import never got into the log file.
"""

from __future__ import annotations

import asyncio
import logging
import os
import sys

from src.utils.logging_setup import configure_logging


def run() -> int:
    """Return the exit code: 0 after a normal stop, 1 after a crash."""
    configure_logging(component="control_bot", log_file=os.getenv("TELEGRAM_BOT_LOG_FILE"))
    try:
        from src.telegram.control_bot.bot import main
    except Exception:
        logging.getLogger("TelegramControl.start").critical("The panel did not start", exc_info=True)
        return 1
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("Bot stopped by user (KeyboardInterrupt)")
    except Exception:
        # main() logs only what fails after its own setup; a wrong token fails before that
        logging.getLogger("TelegramControl.start").critical("The panel stopped with an error", exc_info=True)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(run())
