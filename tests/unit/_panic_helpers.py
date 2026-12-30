"""Shared helpers of the test_telegram_control_panic family of tests."""

from __future__ import annotations

import asyncio
import re
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiogram import types


class CallTracker:
    """Tracks sequence and order of operations across state and API calls."""

    def __init__(self) -> None:
        self.seq = 0
        self.calls: list[dict[str, Any]] = []

    def log(self, name: str, *args: Any, **kwargs: Any) -> dict[str, Any]:
        self.seq += 1
        entry = {"seq": self.seq, "name": name, "args": args, "kwargs": kwargs}
        self.calls.append(entry)
        return entry


def extract_cursor(args: tuple[Any, ...], kwargs: dict[str, Any]) -> str | None:
    """Extract cursor parameter from get_user_offers_v2 invocation."""
    if "cursor" in kwargs:
        return kwargs["cursor"]
    if len(args) > 2:
        return args[2]
    return None


def make_mock_client(
    tracker: CallTracker,
    list_responses: Any = None,
    batch_responses: Any = None,
) -> MagicMock:
    """Create a mock DMarketAPIClient with tracked calls and customizable responses."""
    client = MagicMock()
    list_calls: list[dict[str, Any]] = []
    delete_calls: list[dict[str, Any]] = []

    list_idx = [0]

    async def mock_get_user_offers(*args: Any, **kwargs: Any) -> Any:
        cursor = extract_cursor(args, kwargs)
        log_kwargs = dict(kwargs)
        log_kwargs["cursor"] = cursor
        entry = tracker.log("get_user_offers_v2", *args, **log_kwargs)
        list_calls.append(entry)

        if callable(list_responses):
            call_kwargs = {k: v for k, v in kwargs.items() if k != "cursor"}
            res = list_responses(*args, cursor=cursor, **call_kwargs)
            if isinstance(res, Exception):
                raise res
            return res
        if isinstance(list_responses, Exception):
            raise list_responses
        if isinstance(list_responses, dict):
            return list_responses
        if isinstance(list_responses, list):
            if list_idx[0] < len(list_responses):
                res = list_responses[list_idx[0]]
                list_idx[0] += 1
                if isinstance(res, Exception):
                    raise res
                return res
            return {"items": []}
        return {"items": []}

    delete_idx = [0]

    async def mock_batch_delete(*args: Any, **kwargs: Any) -> Any:
        offer_ids = args[0] if args else kwargs.get("offer_ids", [])
        log_kwargs = dict(kwargs)
        log_kwargs["offer_ids"] = offer_ids
        entry = tracker.log("batch_delete_offers_v2", *args, **log_kwargs)
        delete_calls.append(entry)

        if callable(batch_responses):
            call_kwargs = {k: v for k, v in kwargs.items() if k != "offer_ids"}
            res = batch_responses(*args, offer_ids=offer_ids, **call_kwargs)
            if isinstance(res, Exception):
                raise res
            return res
        if isinstance(batch_responses, Exception):
            raise batch_responses
        if isinstance(batch_responses, dict):
            return batch_responses
        if isinstance(batch_responses, list):
            if delete_idx[0] < len(batch_responses):
                res = batch_responses[delete_idx[0]]
                delete_idx[0] += 1
                if isinstance(res, Exception):
                    raise res
                return res
            return {"offers": [{"id": oid} for oid in offer_ids]}
        return {"offers": [{"id": oid} for oid in offer_ids]}

    close_mock = AsyncMock()

    async def mock_close(*args: Any, **kwargs: Any) -> None:
        tracker.log("close", *args, **kwargs)
        await close_mock(*args, **kwargs)

    client.get_user_offers_v2 = AsyncMock(side_effect=mock_get_user_offers)
    client.batch_delete_offers_v2 = AsyncMock(side_effect=mock_batch_delete)
    client.close = AsyncMock(side_effect=mock_close)
    client._close_mock = close_mock
    client._list_calls = list_calls
    client._delete_calls = delete_calls
    return client


def make_state(
    client: Any = None,
    tracker: CallTracker | None = None,
    stop_side_effect: Any = None,
) -> SimpleNamespace:
    """Create a state object matching control.BotState."""
    stop_mock = AsyncMock(return_value=True, side_effect=stop_side_effect)
    if tracker is not None:
        orig_stop = stop_mock

        async def tracked_stop(*args: Any, **kwargs: Any) -> Any:
            tracker.log("state_stop", *args, **kwargs)
            return await orig_stop(*args, **kwargs)

        stop_mock = AsyncMock(side_effect=tracked_stop)

    return SimpleNamespace(
        lock=asyncio.Lock(),
        client=client,
        stop=stop_mock,
    )


def make_message() -> AsyncMock:
    """Create a mock aiogram Message."""
    msg = AsyncMock(spec=types.Message)
    msg.from_user = MagicMock()
    msg.from_user.id = 12345
    msg.answer = AsyncMock()
    return msg


REPORT_CONFIRMED_RE = re.compile(r"(?m)^\s*confirmed:")


def parse_report(message_mock: AsyncMock) -> dict[str, Any]:
    r"""Parse the single report message from message.answer calls.

    Raises AssertionError if report message matching '(?m)^\s*confirmed:' is not found.
    """
    calls = message_mock.answer.call_args_list
    report_candidates = []
    for call in calls:
        args, kwargs = call
        text = args[0] if args else kwargs.get("text", "")
        if REPORT_CONFIRMED_RE.search(text):
            report_candidates.append((text, kwargs))

    if not report_candidates:
        sent_texts = [c[0][0] if c[0] else c[1].get("text", "") for c in calls]
        raise AssertionError(
            f"Report message matching '(?m)^\\s*confirmed:' was not found in message.answer calls. "
            f"Total calls: {len(calls)}. Sent texts: {sent_texts}"
        )
    if len(report_candidates) > 1:
        raise AssertionError(f"Expected exactly one report message, found {len(report_candidates)}")

    report_text, report_kwargs = report_candidates[0]

    if "parse_mode" not in report_kwargs or report_kwargs["parse_mode"] is not None:
        raise AssertionError(
            f"Report message kwargs must contain 'parse_mode'=None, got: {report_kwargs.get('parse_mode')!r} (kwargs: {report_kwargs})"
        )

    lines = [line.strip() for line in report_text.strip().splitlines() if line.strip()]
    data: dict[str, str] = {}
    for line in lines:
        if ":" in line:
            k, v = line.split(":", 1)
            data[k.strip()] = v.strip()

    required_keys = [
        "stop_ok",
        "confirmed",
        "failed",
        "unconfirmed",
        "unknown",
        "not_sent",
        "simulated",
        "skipped_no_id",
        "list_complete",
        "failure_codes",
    ]
    for key in required_keys:
        if key not in data:
            raise AssertionError(f"Report missing required key '{key}'. Full report:\n{report_text}")

    parsed: dict[str, Any] = {}
    parsed["stop_ok"] = data["stop_ok"]
    if parsed["stop_ok"] not in ("yes", "no"):
        raise AssertionError(f"stop_ok must be 'yes' or 'no', got: {parsed['stop_ok']!r}")

    for k in [
        "confirmed",
        "failed",
        "unconfirmed",
        "unknown",
        "not_sent",
        "simulated",
        "skipped_no_id",
    ]:
        try:
            parsed[k] = int(data[k])
        except ValueError:
            raise AssertionError(f"Report key '{k}' must be integer, got: {data[k]!r}")

    parsed["list_complete"] = data["list_complete"]
    if parsed["list_complete"] not in ("yes", "no"):
        raise AssertionError(f"list_complete must be 'yes' or 'no', got: {parsed['list_complete']!r}")

    parsed["failure_codes"] = data["failure_codes"]
    parsed["_text"] = report_text
    return parsed


def assert_contract_invariants(message_mock: AsyncMock, report: dict[str, Any]) -> None:
    """Verify invariants across all sent messages."""
    calls = message_mock.answer.call_args_list
    confirmed = report["confirmed"]
    cancelled_pattern = re.compile(r"Отменено предложений:\s*(\d+)", re.IGNORECASE)
    for call in calls:
        args, kwargs = call
        text = args[0] if args else kwargs.get("text", "")
        if "Internal error" in text:
            raise AssertionError(f"Found 'Internal error' in message: {text!r}")
        if "boom" in text:
            raise AssertionError(f"Found exception text 'boom' in message: {text!r}")
        match = cancelled_pattern.search(text)
        if match:
            cnt = int(match.group(1))
            if cnt != confirmed:
                raise AssertionError(f"Message has 'Отменено предложений: {cnt}', but confirmed={confirmed} in report")


def assert_verdict(message_mock: AsyncMock, report: dict[str, Any], expected_safe: bool) -> None:
    """Verify verdict message content and safety claims."""
    calls = message_mock.answer.call_args_list
    if not calls:
        raise AssertionError("No messages were sent")
    last_args, last_kwargs = calls[-1]
    last_text = last_args[0] if last_args else last_kwargs.get("text", "")
    all_texts = [c[0][0] if c[0] else c[1].get("text", "") for c in calls]

    is_safe = (
        report["list_complete"] == "yes"
        and report["stop_ok"] == "yes"
        and report["failed"] == 0
        and report["unconfirmed"] == 0
        and report["unknown"] == 0
        and report["not_sent"] == 0
        and report["simulated"] == 0
        and report["skipped_no_id"] == 0
    )
    if is_safe != expected_safe:
        raise AssertionError(
            f"Calculated is_safe={is_safe} does not match expected_safe={expected_safe} for report: {report}"
        )

    if expected_safe:
        if "Паника завершена" not in last_text:
            raise AssertionError(f"Expected safe verdict containing 'Паника завершена', got: {last_text!r}")
    else:
        for t in all_texts:
            if "Паника завершена" in t:
                raise AssertionError(f"Unsafe scenario must NOT contain 'Паника завершена' in any message, found in: {t!r}")
        if "НЕ подтверждена" not in last_text or "DMarket" not in last_text:
            raise AssertionError(
                f"Expected unsafe verdict containing 'НЕ подтверждена' and 'DMarket', got: {last_text!r}"
            )


@pytest.fixture(autouse=True)
def setup_panic_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Ensure safe mocks for all tests so real client and network are never used."""
    monkeypatch.setattr(
        "src.telegram.control_bot.commands.panic_offers.DMarketAPIClient",
        MagicMock(side_effect=AssertionError("real client constructed")),
    )
    mock_config = MagicMock()
    mock_config.GAME_ID = "test-game"
    mock_config.PUBLIC_KEY = "pk-test"
    for module in ("control", "panic_offers"):
        monkeypatch.setattr(f"src.telegram.control_bot.commands.{module}.Config", mock_config)
    monkeypatch.setattr(
        "src.telegram.control_bot.resilience.get_dmarket_secret",
        lambda: "sec-test",
    )


def use_state(monkeypatch: pytest.MonkeyPatch, state: Any) -> None:
    """The /panic command and its offer helpers live in two modules: both must see the test state."""
    for module in ("control", "panic_offers"):
        monkeypatch.setattr(f"src.telegram.control_bot.commands.{module}.state", state)
