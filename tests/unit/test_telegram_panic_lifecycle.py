"""/panic: stopping the bot, the client in use and the state lock."""

from __future__ import annotations

import asyncio
import re
from typing import Any
from unittest.mock import MagicMock

import pytest

from src.telegram.control_bot.commands.control import cmd_panic
from tests.unit._panic_helpers import (  # noqa: F401
    CallTracker,
    assert_contract_invariants,
    assert_verdict,
    make_message,
    make_mock_client,
    make_state,
    parse_report,
    setup_panic_environment,
    use_state,
)


@pytest.mark.asyncio
async def test_panic_dry_run_simulation(monkeypatch: pytest.MonkeyPatch) -> None:
    """T16: DRY_RUN simulation response recognized as simulated."""
    tracker = CallTracker()
    items = [{"offerId": f"o{i}", "attributes": {"id": f"A{i}"}} for i in range(150)]
    sim_resp = {"status": "success", "simulated": True, "message": "Simulation Mode Active"}

    client = make_mock_client(tracker, list_responses=[{"items": items}], batch_responses=sim_resp)
    state = make_state(client=client, tracker=tracker)
    use_state(monkeypatch, state)

    msg = make_message()
    await cmd_panic(msg)

    assert len(client._delete_calls) == 2
    assert [len(c["kwargs"]["offer_ids"]) for c in client._delete_calls] == [100, 50]

    report = parse_report(msg)
    assert report["simulated"] == 150
    assert report["confirmed"] == 0
    assert "simulated" in report["_text"].lower()
    assert_contract_invariants(msg, report)
    assert_verdict(msg, report, expected_safe=False)


@pytest.mark.asyncio
@pytest.mark.parametrize("scenario", ["normal", "error"])
async def test_panic_temporary_client_cleanup(
    monkeypatch: pytest.MonkeyPatch, scenario: str
) -> None:
    """T18: Temporary client created when state.client is None; closed and reset in finally."""
    tracker = CallTracker()
    if scenario == "normal":
        items = [{"offerId": f"o{i}", "attributes": {"id": f"A{i}"}} for i in range(3)]
        mock_client = make_mock_client(tracker, list_responses=[{"items": items}])
    else:
        mock_client = make_mock_client(tracker, list_responses=RuntimeError("boom"))

    created_clients: list[MagicMock] = []

    def mock_client_factory(*args: Any, **kwargs: Any) -> MagicMock:
        created_clients.append(mock_client)
        return mock_client

    monkeypatch.setattr(
        "src.telegram.control_bot.commands.panic_offers.DMarketAPIClient",
        mock_client_factory,
    )

    state = make_state(client=None, tracker=tracker)
    use_state(monkeypatch, state)

    msg = make_message()
    await cmd_panic(msg)

    assert len(created_clients) == 1
    assert mock_client._close_mock.await_count == 1
    assert state.client is None


@pytest.mark.asyncio
async def test_panic_shared_client_not_touched(monkeypatch: pytest.MonkeyPatch) -> None:
    """T19: Shared client in state.client is not closed and not recreated."""
    tracker = CallTracker()
    items = [{"offerId": f"o{i}", "attributes": {"id": f"A{i}"}} for i in range(2)]
    mock_client = make_mock_client(tracker, list_responses=[{"items": items}])

    client_factory_called = [False]

    def mock_client_factory(*args: Any, **kwargs: Any) -> MagicMock:
        client_factory_called[0] = True
        return mock_client

    monkeypatch.setattr(
        "src.telegram.control_bot.commands.panic_offers.DMarketAPIClient",
        mock_client_factory,
    )

    state = make_state(client=mock_client, tracker=tracker)
    use_state(monkeypatch, state)

    msg = make_message()
    await cmd_panic(msg)

    assert not client_factory_called[0]
    assert mock_client._close_mock.await_count == 0
    assert state.client is mock_client


@pytest.mark.asyncio
async def test_panic_stop_awaited_before_first_list(monkeypatch: pytest.MonkeyPatch) -> None:
    """T20: state.stop awaited exactly once and strictly before first list call."""
    tracker = CallTracker()
    items = [{"offerId": "o1", "attributes": {"id": "A1"}}]
    mock_client = make_mock_client(tracker, list_responses=[{"items": items}])

    state = make_state(client=mock_client, tracker=tracker)
    use_state(monkeypatch, state)

    msg = make_message()
    await cmd_panic(msg)

    assert state.stop.await_count == 1

    stop_calls = [c for c in tracker.calls if c["name"] == "state_stop"]
    list_calls = [c for c in tracker.calls if c["name"] == "get_user_offers_v2"]

    assert len(stop_calls) == 1
    assert len(list_calls) >= 1
    assert stop_calls[0]["seq"] < list_calls[0]["seq"], "state.stop must be awaited before get_user_offers_v2"


@pytest.mark.asyncio
async def test_panic_stop_exception_still_cancels_offers(monkeypatch: pytest.MonkeyPatch) -> None:
    """T21: Exception from state.stop() does not abort panic; offers cancelled, stop_ok=no."""
    tracker = CallTracker()
    items = [{"offerId": f"o{i}", "attributes": {"id": f"A{i}"}} for i in range(3)]
    client = make_mock_client(tracker, list_responses=[{"items": items}])
    state = make_state(
        client=client,
        tracker=tracker,
        stop_side_effect=RuntimeError("stop boom"),
    )
    use_state(monkeypatch, state)

    msg = make_message()
    await cmd_panic(msg)

    assert len(client._list_calls) >= 1
    assert len(client._delete_calls) == 1
    assert client._delete_calls[0]["kwargs"]["offer_ids"] == ["o0", "o1", "o2"]
    assert state.stop.await_count == 1

    report = parse_report(msg)
    assert report["confirmed"] == 3
    assert report["stop_ok"] == "no"
    assert_contract_invariants(msg, report)
    assert_verdict(msg, report, expected_safe=False)


@pytest.mark.asyncio
async def test_panic_stop_returns_false_is_not_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """G1: stop() returning False means bot was not running, which is not an error (stop_ok=yes)."""
    tracker = CallTracker()
    items = [{"offerId": f"o{i}", "attributes": {"id": f"A{i}"}} for i in range(3)]
    client = make_mock_client(tracker, list_responses=[{"items": items}])
    state = make_state(
        client=client,
        tracker=tracker,
        stop_side_effect=lambda *a, **k: False,
    )
    use_state(monkeypatch, state)

    msg = make_message()
    await cmd_panic(msg)

    assert state.stop.await_count == 1
    assert len(client._list_calls) == 1
    assert len(client._delete_calls) == 1
    assert client._delete_calls[0]["kwargs"]["offer_ids"] == ["o0", "o1", "o2"]

    report = parse_report(msg)
    assert report["stop_ok"] == "yes"
    assert report["confirmed"] == 3
    assert report["failed"] == 0
    assert report["unconfirmed"] == 0
    assert report["unknown"] == 0
    assert report["not_sent"] == 0
    assert report["simulated"] == 0
    assert report["skipped_no_id"] == 0
    assert report["list_complete"] == "yes"

    assert_verdict(msg, report, expected_safe=True)
    calls = msg.answer.call_args_list
    assert len(calls) > 0
    last_text = calls[-1][0][0] if calls[-1][0] else calls[-1][1].get("text", "")
    all_texts = [c[0][0] if c[0] else c[1].get("text", "") for c in calls]
    assert "Паника завершена" in last_text
    assert not any("НЕ подтверждена" in t for t in all_texts)
    assert_contract_invariants(msg, report)
@pytest.mark.asyncio
async def test_panic_report_scope_matches_game_id(monkeypatch: pytest.MonkeyPatch) -> None:
    """S1: Panic report includes 'scope: <GAME_ID>' matching first positional arg of get_user_offers_v2."""
    tracker = CallTracker()
    items = [{"offerId": f"o{i}", "attributes": {"id": f"A{i}"}} for i in range(3)]
    client = make_mock_client(tracker, list_responses=[{"items": items}])
    state = make_state(client=client, tracker=tracker)
    use_state(monkeypatch, state)

    msg = make_message()
    await cmd_panic(msg)

    assert len(client._list_calls) == 1
    call_arg = client._list_calls[0]["args"][0]
    assert call_arg == "test-game"

    report = parse_report(msg)
    if "scope" not in report:
        scope_match = re.search(r"(?m)^\s*scope:\s*(.+)$", report["_text"])
        report["scope"] = scope_match.group(1).strip() if scope_match else None

    assert report["scope"] == "test-game"
    assert report["scope"] == call_arg
    assert report["confirmed"] == 3
    assert report["list_complete"] == "yes"
    assert report["stop_ok"] == "yes"

    assert_verdict(msg, report, expected_safe=True)
    assert_contract_invariants(msg, report)
@pytest.mark.asyncio
async def test_panic_holds_state_lock_during_cancel(monkeypatch: pytest.MonkeyPatch) -> None:
    """L1: state.lock is held during all list and delete API calls in _cancel_all_offers."""
    tracker = CallTracker()
    lock_records: list[bool] = []

    state = make_state(client=None, tracker=tracker)
    if not isinstance(state.lock, asyncio.Lock):
        state.lock = asyncio.Lock()

    items = [{"offerId": f"o{i}", "attributes": {"id": f"A{i}"}} for i in range(3)]

    def mock_list(*args: Any, **kwargs: Any) -> dict[str, Any]:
        lock_records.append(state.lock.locked())
        return {"items": items}

    def mock_batch(*args: Any, offer_ids: list[str] | None = None, **kwargs: Any) -> dict[str, Any]:
        lock_records.append(state.lock.locked())
        ids = offer_ids or []
        return {"offers": [{"id": oid} for oid in ids]}

    client = make_mock_client(
        tracker,
        list_responses=mock_list,
        batch_responses=mock_batch,
    )
    state.client = client
    use_state(monkeypatch, state)

    msg = make_message()
    await cmd_panic(msg)

    assert len(client._list_calls) >= 1
    assert len(client._delete_calls) >= 1
    assert all(lock_records)
    assert not state.lock.locked()
