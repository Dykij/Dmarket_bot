"""
commands — All /command and reply-keyboard button handlers.

Composed from focused sub-modules, each with its own router:
    lifecycle.py  — /start, /help, /settings
    errors.py     — /errors (последние ошибки процесса)
    notify.py     — /notify (выключатели отчётов, тихие часы)
    control.py    — /start_bot, /stop_bot, /panic (and _cancel_all_offers)
    views.py      — /balance, /status, /inventory, /profits, /portfolio, /daily, /analyze, /sell, /prices
    sell_item.py  — /sell_item (manual single-item sell)
    test.py       — /test (with FSM), /cancel (TestItemFSM, _do_test)
    utils.py      — /clock, /refresh

The combined `router` here is what `bot.py` mounts on the dispatcher.
"""

from __future__ import annotations

from aiogram import Router

from ..keyboards import BTN_PANIC, BTN_START, BTN_STOP, BTN_TEST
from . import control, errors, lifecycle, notify, sell_item, test, utils, views
from .control import _cancel_all_offers, cmd_panic, cmd_start_bot, cmd_stop_bot
from .lifecycle import cmd_help, cmd_settings, cmd_start
from .sell_item import (
    cb_sell_item_cancel,
    cb_sell_item_confirm,
    cb_sell_item_pick,
    cmd_sell_item,
    execute_sell_item,
    prepare_sell_item,
)
from .test import TestItemFSM, _do_test, cmd_cancel, cmd_test, cmd_test_btn, cmd_test_receive
from .utils import cmd_clock, cmd_refresh
from .views import (
    cmd_analyze,
    cmd_balance,
    cmd_daily,
    cmd_inventory,
    cmd_portfolio,
    cmd_prices,
    cmd_profits,
    cmd_sell_top,
    cmd_status,
)

router = Router(name="telegram-control-commands")
router.include_router(lifecycle.router)
router.include_router(control.router)
router.include_router(views.router)
router.include_router(sell_item.router)
router.include_router(utils.router)
router.include_router(errors.router)
router.include_router(notify.router)
router.include_router(test.router)  # last: its dialog takes any text

__all__ = [
    "router",
    "BTN_PANIC", "BTN_START", "BTN_STOP", "BTN_TEST",
    "TestItemFSM",
    "cmd_start", "cmd_help", "cmd_settings",
    "cmd_start_bot", "cmd_stop_bot", "cmd_panic", "_cancel_all_offers",
    "cmd_balance", "cmd_status", "cmd_inventory", "cmd_profits",
    "cmd_portfolio", "cmd_daily", "cmd_analyze", "cmd_sell_top", "cmd_prices",
    "cmd_sell_item", "cb_sell_item_pick", "cb_sell_item_confirm", "cb_sell_item_cancel",
    "prepare_sell_item", "execute_sell_item",
    "cmd_test", "cmd_test_btn", "cmd_test_receive", "cmd_cancel", "_do_test",
    "cmd_clock", "cmd_refresh",
]
