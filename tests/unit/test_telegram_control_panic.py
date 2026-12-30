"""Unit tests for /panic command (src/telegram/control_bot/commands/control.py).

Part 2: Characterization & Red Tests.
Testing contract (C1-C5):
1. Exactly one report message sent with parse_mode=None (kwargs['parse_mode'] is None).
   Lines: stop_ok (yes|no), confirmed, failed, unconfirmed, unknown, not_sent,
   simulated, skipped_no_id, list_complete (yes|no), failure_codes.
2. Last message verdict: "Паника завершена" ONLY if list_complete=yes, stop_ok=yes,
   and all non-confirmed counts are 0 (failed = unconfirmed = unknown = not_sent =
   simulated = skipped_no_id = 0); otherwise "НЕ подтверждена" and "DMarket" in last message,
   and "Паника завершена" must not appear in any message.
3. Invariants: No "Internal error" in any message; if "Cancelled N" appears, N == confirmed.
   C5: No message contains exception text (e.g. "boom").
4. Empty list: "Активных предложений не найдено" in message, confirmed: 0, list_complete: yes, verdict safe.
5. Deletion starts after all pages are fetched (all list calls before first delete),
   chunk size 100, no retries of failed chunks on delete.
6. C1 & C2 (R10): Exception from state.stop() does not abort /panic; logged, offers
   cancelled as usual, stop_ok: no in report, verdict unsafe. If stop() returns False,
   that is not an error (stop_ok: yes).
7. C4: failed[] entries matched by offerId OR by assetId (attributes.id) with whitespace
   stripping; failed[] has priority over offers[].
"""

from __future__ import annotations

from typing import Any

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

# ==============================================================================
# Matrix Tests (T01 - T20)
# ==============================================================================


@pytest.mark.asyncio
async def test_panic_three_pages_pagination_and_chunks(monkeypatch: pytest.MonkeyPatch) -> None:
    """T01: 3 pages (100, 100, 50). All list calls before first delete; chunks of 100."""
    tracker = CallTracker()
    page1 = {
        "items": [{"offerId": f"o{i}", "attributes": {"id": f"A{i}"}} for i in range(100)],
        "cursor": "c1",
    }
    page2 = {
        "items": [{"offerId": f"o{i}", "attributes": {"id": f"A{i}"}} for i in range(100, 200)],
        "cursor": "c2",
    }
    page3 = {
        "items": [{"offerId": f"o{i}", "attributes": {"id": f"A{i}"}} for i in range(200, 250)],
    }

    client = make_mock_client(tracker, list_responses=[page1, page2, page3])
    state = make_state(client=client, tracker=tracker)
    use_state(monkeypatch, state)

    msg = make_message()
    await cmd_panic(msg)

    # 3 list calls with cursors [None, "c1", "c2"]
    assert len(client._list_calls) == 3
    assert client._list_calls[0]["kwargs"]["cursor"] is None
    assert client._list_calls[1]["kwargs"]["cursor"] == "c1"
    assert client._list_calls[2]["kwargs"]["cursor"] == "c2"

    # All list calls must occur before first delete call
    assert len(client._delete_calls) == 3
    last_list_seq = client._list_calls[-1]["seq"]
    first_del_seq = client._delete_calls[0]["seq"]
    assert last_list_seq < first_del_seq, "All list calls must occur before first delete call"

    # Delete calls chunks: 100, 100, 50
    del_chunk_sizes = [len(call["kwargs"]["offer_ids"]) for call in client._delete_calls]
    assert del_chunk_sizes == [100, 100, 50]

    # Union of ids: o0..o249, each exactly once
    all_deleted_ids = []
    for call in client._delete_calls:
        all_deleted_ids.extend(call["kwargs"]["offer_ids"])
    expected_ids = [f"o{i}" for i in range(250)]
    assert all_deleted_ids == expected_ids

    report = parse_report(msg)
    assert report["confirmed"] == 250
    assert report["list_complete"] == "yes"
    assert_contract_invariants(msg, report)
    assert_verdict(msg, report, expected_safe=True)


@pytest.mark.asyncio
async def test_panic_empty_cursor_ends_pagination(monkeypatch: pytest.MonkeyPatch) -> None:
    """T02: Empty cursor string ends pagination."""
    tracker = CallTracker()
    page1 = {
        "items": [{"offerId": f"o{i}", "attributes": {"id": f"A{i}"}} for i in range(5)],
        "cursor": "",
    }
    client = make_mock_client(tracker, list_responses=[page1])
    state = make_state(client=client, tracker=tracker)
    use_state(monkeypatch, state)

    msg = make_message()
    await cmd_panic(msg)

    assert len(client._list_calls) == 1
    report = parse_report(msg)
    assert report["confirmed"] == 5
    assert report["list_complete"] == "yes"
    assert_contract_invariants(msg, report)
    assert_verdict(msg, report, expected_safe=True)


@pytest.mark.asyncio
async def test_panic_empty_offers_list(monkeypatch: pytest.MonkeyPatch) -> None:
    """T03: Empty offers list -> batch not called, 'Активных предложений не найдено', safe verdict."""
    tracker = CallTracker()
    client = make_mock_client(tracker, list_responses=[{"items": []}])
    state = make_state(client=client, tracker=tracker)
    use_state(monkeypatch, state)

    msg = make_message()
    await cmd_panic(msg)

    assert len(client._delete_calls) == 0
    all_texts = [c[0][0] if c[0] else c[1].get("text", "") for c in msg.answer.call_args_list]
    assert any("Активных предложений не найдено" in t for t in all_texts), f"Expected empty-list text in texts: {all_texts}"

    report = parse_report(msg)
    assert report["confirmed"] == 0
    assert report["list_complete"] == "yes"
    assert_contract_invariants(msg, report)
    assert_verdict(msg, report, expected_safe=True)


@pytest.mark.asyncio
async def test_panic_cursor_repeat_stops_pagination(monkeypatch: pytest.MonkeyPatch) -> None:
    """T04: Repeating cursor stops pagination to avoid infinite loops."""
    tracker = CallTracker()
    page1 = {
        "items": [{"offerId": f"o{i}", "attributes": {"id": f"A{i}"}} for i in range(10)],
        "cursor": "c1",
    }
    page2 = {
        "items": [{"offerId": f"o{i}", "attributes": {"id": f"A{i}"}} for i in range(10, 20)],
        "cursor": "c1",  # Repeated cursor
    }
    page3 = {
        "items": [{"offerId": f"o{i}", "attributes": {"id": f"A{i}"}} for i in range(20, 30)],
        "cursor": "c3",
    }

    client = make_mock_client(tracker, list_responses=[page1, page2, page3])
    state = make_state(client=client, tracker=tracker)
    use_state(monkeypatch, state)

    msg = make_message()
    await cmd_panic(msg)

    # Exactly 2 list calls; page 3 must not be requested
    assert len(client._list_calls) == 2

    # Exactly 1 batch delete with gathered 20 offers
    assert len(client._delete_calls) == 1
    assert client._delete_calls[0]["kwargs"]["offer_ids"] == [f"o{i}" for i in range(20)]

    report = parse_report(msg)
    assert report["list_complete"] == "no"
    assert_contract_invariants(msg, report)
    assert_verdict(msg, report, expected_safe=False)


@pytest.mark.asyncio
async def test_panic_page_limit_enforced(monkeypatch: pytest.MonkeyPatch) -> None:
    """T05: Page limit enforced at 100 pages when API returns infinite pages."""
    tracker = CallTracker()
    page_count = 0

    def infinite_pages(*args: Any, cursor: str | None = None, **kwargs: Any) -> dict[str, Any]:
        nonlocal page_count
        curr = page_count
        page_count += 1
        return {
            "items": [{"offerId": f"o{curr}", "attributes": {"id": f"A{curr}"}}],
            "cursor": f"c{curr + 1}",
        }

    client = make_mock_client(tracker, list_responses=infinite_pages)
    state = make_state(client=client, tracker=tracker)
    use_state(monkeypatch, state)

    msg = make_message()
    await cmd_panic(msg)

    assert len(client._list_calls) == 100
    assert len(client._delete_calls) == 1
    delete_ids = client._delete_calls[0]["kwargs"]["offer_ids"]
    assert len(delete_ids) == 100
    assert len(set(delete_ids)) == 100

    report = parse_report(msg)
    assert report["list_complete"] == "no"
    assert_contract_invariants(msg, report)
    assert_verdict(msg, report, expected_safe=False)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "first_page_payload",
    [{}, None, [], "x", {"items": "bad"}, {"items": None}],
)
async def test_panic_invalid_items_first_page(
    monkeypatch: pytest.MonkeyPatch, first_page_payload: Any
) -> None:
    """T06: First page without a valid items list stops listing without delete call."""
    tracker = CallTracker()
    client = make_mock_client(tracker, list_responses=[first_page_payload])
    state = make_state(client=client, tracker=tracker)
    use_state(monkeypatch, state)

    msg = make_message()
    await cmd_panic(msg)

    assert len(client._list_calls) == 1
    assert len(client._delete_calls) == 0

    report = parse_report(msg)
    assert report["list_complete"] == "no"
    assert_contract_invariants(msg, report)
    assert_verdict(msg, report, expected_safe=False)


@pytest.mark.asyncio
async def test_panic_garbage_elements_skipped(monkeypatch: pytest.MonkeyPatch) -> None:
    """T07: Malformed items on a page are skipped and reported in skipped_no_id."""
    tracker = CallTracker()
    raw_items = [
        {"offerId": "o1", "attributes": {"id": "A1"}},
        {"offerId": "  "},
        {},
        "str",
        None,
        5,
        {"offerId": 777},
    ]
    client = make_mock_client(tracker, list_responses=[{"items": raw_items}])
    state = make_state(client=client, tracker=tracker)
    use_state(monkeypatch, state)

    msg = make_message()
    await cmd_panic(msg)

    assert len(client._delete_calls) == 1
    assert client._delete_calls[0]["kwargs"]["offer_ids"] == ["o1", "777"]

    report = parse_report(msg)
    assert report["skipped_no_id"] == 5
    assert report["confirmed"] == 2
    assert_contract_invariants(msg, report)
    assert_verdict(msg, report, expected_safe=False)


@pytest.mark.asyncio
async def test_panic_deduplication_and_strip(monkeypatch: pytest.MonkeyPatch) -> None:
    """T08: Whitespace stripping and deduplication preserving order of first appearance."""
    tracker = CallTracker()
    page1 = {
        "items": [
            {"offerId": "o1", "attributes": {"id": "A1"}},
            {"offerId": " o1 ", "attributes": {"id": "A1"}},
            {"offerId": "o2", "attributes": {"id": "A2"}},
        ],
        "cursor": "c1",
    }
    page2 = {
        "items": [
            {"offerId": "o2", "attributes": {"id": "A2"}},
            {"offerId": "o3", "attributes": {"id": "A3"}},
        ],
    }
    client = make_mock_client(tracker, list_responses=[page1, page2])
    state = make_state(client=client, tracker=tracker)
    use_state(monkeypatch, state)

    msg = make_message()
    await cmd_panic(msg)

    assert len(client._delete_calls) == 1
    assert client._delete_calls[0]["kwargs"]["offer_ids"] == ["o1", "o2", "o3"]

    report = parse_report(msg)
    assert report["confirmed"] == 3
    assert report["skipped_no_id"] == 0
    assert report["list_complete"] == "yes"
    assert_contract_invariants(msg, report)
    assert_verdict(msg, report, expected_safe=True)


@pytest.mark.asyncio
async def test_panic_exception_on_reading_page_two(monkeypatch: pytest.MonkeyPatch) -> None:
    """T15: Exception on reading page 2 still deletes gathered items from page 1."""
    tracker = CallTracker()
    page1 = {
        "items": [{"offerId": f"o{i}", "attributes": {"id": f"A{i}"}} for i in range(100)],
        "cursor": "c1",
    }
    client = make_mock_client(tracker, list_responses=[page1, RuntimeError("boom")])
    state = make_state(client=client, tracker=tracker)
    use_state(monkeypatch, state)

    msg = make_message()
    await cmd_panic(msg)

    # 2 list calls
    assert len(client._list_calls) == 2

    # 1 batch delete with 100 gathered ids
    assert len(client._delete_calls) == 1
    assert client._delete_calls[0]["kwargs"]["offer_ids"] == [f"o{i}" for i in range(100)]

    report = parse_report(msg)
    assert report["confirmed"] == 100
    assert report["list_complete"] == "no"
    assert_contract_invariants(msg, report)
    assert_verdict(msg, report, expected_safe=False)


@pytest.mark.asyncio
async def test_panic_null_cursor_ends_pagination(monkeypatch: pytest.MonkeyPatch) -> None:
    """G2: Cursor with value None ends pagination."""
    tracker = CallTracker()
    page1 = {
        "items": [{"offerId": f"o{i}", "attributes": {"id": f"A{i}"}} for i in range(5)],
        "cursor": None,
    }
    client = make_mock_client(tracker, list_responses=[page1])
    state = make_state(client=client, tracker=tracker)
    use_state(monkeypatch, state)

    msg = make_message()
    await cmd_panic(msg)

    assert len(client._list_calls) == 1
    assert len(client._delete_calls) == 1
    assert client._delete_calls[0]["kwargs"]["offer_ids"] == [f"o{i}" for i in range(5)]
    report = parse_report(msg)
    assert report["confirmed"] == 5
    assert report["list_complete"] == "yes"
    assert_contract_invariants(msg, report)
    assert_verdict(msg, report, expected_safe=True)


