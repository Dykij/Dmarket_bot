"""/panic: how DMarket answers to offer deletion are counted."""

from __future__ import annotations

from typing import Any

import pytest

from src.api.dmarket_api_client.backoff import CircuitOpenError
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
async def test_panic_failed_priority_over_offers(monkeypatch: pytest.MonkeyPatch) -> None:
    """T09: Entries in failed[] override presence in offers[]."""
    tracker = CallTracker()
    items = [{"offerId": f"o{i}", "attributes": {"id": f"A{i}"}} for i in range(5)]
    batch_resp = {
        "offers": [{"id": f"o{i}"} for i in range(5)],
        "failed": [{"offerId": "o2", "code": "OFFER_LOCKED"}],
    }

    client = make_mock_client(tracker, list_responses=[{"items": items}], batch_responses=[batch_resp])
    state = make_state(client=client, tracker=tracker)
    use_state(monkeypatch, state)

    msg = make_message()
    await cmd_panic(msg)

    report = parse_report(msg)
    assert report["confirmed"] == 4
    assert report["failed"] == 1
    assert report["unconfirmed"] == 0
    assert "OFFER_LOCKED" in report["_text"]
    assert_contract_invariants(msg, report)
    assert_verdict(msg, report, expected_safe=False)


@pytest.mark.asyncio
async def test_panic_unconfirmed_offers(monkeypatch: pytest.MonkeyPatch) -> None:
    """T10: Offers not found in either offers[] or failed[] count as unconfirmed."""
    tracker = CallTracker()
    items = [{"offerId": f"o{i}", "attributes": {"id": f"A{i}"}} for i in range(3)]
    batch_resp = {"offers": [{"id": "o0"}]}

    client = make_mock_client(tracker, list_responses=[{"items": items}], batch_responses=[batch_resp])
    state = make_state(client=client, tracker=tracker)
    use_state(monkeypatch, state)

    msg = make_message()
    await cmd_panic(msg)

    report = parse_report(msg)
    assert report["confirmed"] == 1
    assert report["unconfirmed"] == 2
    assert_contract_invariants(msg, report)
    assert_verdict(msg, report, expected_safe=False)


@pytest.mark.asyncio
async def test_panic_confirm_by_asset_id_and_strip(monkeypatch: pytest.MonkeyPatch) -> None:
    """T11: Confirmation by assetId and whitespace stripping."""
    tracker = CallTracker()
    items = [
        {"offerId": "o1", "attributes": {"id": "A1"}},
        {"offerId": "o2", "attributes": {"id": "A2"}},
    ]
    batch_resp = {
        "offers": [{"assetId": " A1 "}, {"id": " o2 "}],
    }

    client = make_mock_client(tracker, list_responses=[{"items": items}], batch_responses=[batch_resp])
    state = make_state(client=client, tracker=tracker)
    use_state(monkeypatch, state)

    msg = make_message()
    await cmd_panic(msg)

    report = parse_report(msg)
    assert report["confirmed"] == 2
    assert report["unconfirmed"] == 0
    assert report["failed"] == 0
    assert_contract_invariants(msg, report)
    assert_verdict(msg, report, expected_safe=True)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "bad_batch_resp",
    [None, [], "ok", 42, {"offers": "x", "failed": {"offerId": "o0"}}],
)
async def test_panic_garbage_batch_response(
    monkeypatch: pytest.MonkeyPatch, bad_batch_resp: Any
) -> None:
    """T12: Malformed batch response treats all chunk items as unconfirmed."""
    tracker = CallTracker()
    items = [{"offerId": f"o{i}", "attributes": {"id": f"A{i}"}} for i in range(3)]
    client = make_mock_client(
        tracker, list_responses=[{"items": items}], batch_responses=[bad_batch_resp]
    )
    state = make_state(client=client, tracker=tracker)
    use_state(monkeypatch, state)

    msg = make_message()
    await cmd_panic(msg)

    report = parse_report(msg)
    assert report["confirmed"] == 0
    assert report["unconfirmed"] == 3
    assert_contract_invariants(msg, report)
    assert_verdict(msg, report, expected_safe=False)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "exc_factory",
    [lambda: RuntimeError("boom"), lambda: TimeoutError()],
)
async def test_panic_exception_on_chunk(
    monkeypatch: pytest.MonkeyPatch, exc_factory: Any
) -> None:
    """T13: Exception on second chunk continues next chunks; items counted as unknown."""
    tracker = CallTracker()
    items = [{"offerId": f"o{i}", "attributes": {"id": f"A{i}"}} for i in range(250)]

    def batch_responses(*args: Any, offer_ids: list[str], **kwargs: Any) -> Any:
        # Second chunk corresponds to ids o100..o199
        if "o100" in offer_ids:
            raise exc_factory()
        return {"offers": [{"id": oid} for oid in offer_ids]}

    client = make_mock_client(tracker, list_responses=[{"items": items}], batch_responses=batch_responses)
    state = make_state(client=client, tracker=tracker)
    use_state(monkeypatch, state)

    msg = make_message()
    await cmd_panic(msg)

    # Exactly 3 delete calls
    assert len(client._delete_calls) == 3

    # Second chunk ids (o100-o199) passed exactly once across all delete calls (no retries)
    all_deleted_ids = []
    for call in client._delete_calls:
        all_deleted_ids.extend(call["kwargs"]["offer_ids"])
    chunk2_ids = [f"o{i}" for i in range(100, 200)]
    for cid in chunk2_ids:
        assert all_deleted_ids.count(cid) == 1

    report = parse_report(msg)
    assert report["confirmed"] == 150
    assert report["unknown"] == 100
    assert_contract_invariants(msg, report)
    assert_verdict(msg, report, expected_safe=False)


@pytest.mark.asyncio
async def test_panic_circuit_breaker_on_chunk(monkeypatch: pytest.MonkeyPatch) -> None:
    """T14: CircuitOpenError halts subsequent chunks; unattempted counted as not_sent."""
    tracker = CallTracker()
    items = [{"offerId": f"o{i}", "attributes": {"id": f"A{i}"}} for i in range(250)]

    def batch_responses(*args: Any, offer_ids: list[str], **kwargs: Any) -> Any:
        if "o100" in offer_ids:
            raise CircuitOpenError(breaker_name="dmarket_api", cooldown_remaining=30.0)
        return {"offers": [{"id": oid} for oid in offer_ids]}

    client = make_mock_client(tracker, list_responses=[{"items": items}], batch_responses=batch_responses)
    state = make_state(client=client, tracker=tracker)
    use_state(monkeypatch, state)

    msg = make_message()
    await cmd_panic(msg)

    # Exactly 2 delete calls (chunk 1 and chunk 2 which tripped breaker; chunk 3 aborted)
    assert len(client._delete_calls) == 2

    report = parse_report(msg)
    assert report["confirmed"] == 100
    assert report["not_sent"] == 150
    assert report["unknown"] == 0
    assert_contract_invariants(msg, report)
    assert_verdict(msg, report, expected_safe=False)


@pytest.mark.asyncio
async def test_panic_failure_codes_limit_and_plain_text(monkeypatch: pytest.MonkeyPatch) -> None:
    """T17: Failure codes limit (up to 5 codes) and report sent as plain text."""
    tracker = CallTracker()
    items = [{"offerId": f"o{i}", "attributes": {"id": f"A{i}"}} for i in range(7)]
    codes = ["CODE_A", "CODE_B", "CODE_C", "CODE_D", "CODE_E", "CODE_F"]
    failed_entries = [{"offerId": f"o{i}", "code": codes[i]} for i in range(6)]
    failed_entries.append({"offerId": "o6"})  # 1 without error code

    batch_resp = {"offers": [], "failed": failed_entries}
    client = make_mock_client(tracker, list_responses=[{"items": items}], batch_responses=[batch_resp])
    state = make_state(client=client, tracker=tracker)
    use_state(monkeypatch, state)

    msg = make_message()
    await cmd_panic(msg)

    report = parse_report(msg)
    assert report["failed"] == 7

    # failure_codes should contain 1 to 5 codes
    raw_codes = [c.strip() for c in report["failure_codes"].split(",") if c.strip() and c.strip() != "-"]
    assert 1 <= len(raw_codes) <= 5
    assert set(raw_codes) <= set(codes)

    assert_contract_invariants(msg, report)
    assert_verdict(msg, report, expected_safe=False)


@pytest.mark.asyncio
async def test_panic_failed_matched_by_asset_id(monkeypatch: pytest.MonkeyPatch) -> None:
    """T23: Entries in failed[] matched by assetId (attributes.id) with whitespace strip."""
    tracker = CallTracker()
    items = [{"offerId": f"o{i}", "attributes": {"id": f"A{i}"}} for i in range(3)]
    batch_resp = {
        "offers": [{"id": "o0"}, {"id": "o1"}, {"id": "o2"}],
        "failed": [{"assetId": " A1 ", "code": "OFFER_LOCKED"}],
    }

    client = make_mock_client(tracker, list_responses=[{"items": items}], batch_responses=[batch_resp])
    state = make_state(client=client, tracker=tracker)
    use_state(monkeypatch, state)

    msg = make_message()
    await cmd_panic(msg)

    report = parse_report(msg)
    assert report["confirmed"] == 2
    assert report["failed"] == 1
    assert report["unconfirmed"] == 0
    assert "OFFER_LOCKED" in report["_text"]
    assert_contract_invariants(msg, report)
    assert_verdict(msg, report, expected_safe=False)


# ==============================================================================
# Helper Unit Tests (H1 - H3)
# ==============================================================================


@pytest.mark.asyncio
async def test_helper_callable_list_response_accepts_cursor_keyword_and_positional() -> None:
    """H1: mock_get_user_offers accepts cursor both keyword and positional without duplicate kwargs."""
    tracker = CallTracker()
    client = make_mock_client(
        tracker,
        list_responses=lambda *a, cursor=None, **k: {"seen": cursor},
    )
    r1 = await client.get_user_offers_v2("g", limit=100, cursor="c9")
    assert r1 == {"seen": "c9"}
    r2 = await client.get_user_offers_v2("g", 100, "c8")
    assert r2 == {"seen": "c8"}
    r3 = await client.get_user_offers_v2("g", limit=100)
    assert r3 == {"seen": None}


@pytest.mark.asyncio
async def test_helper_callable_batch_response_accepts_offer_ids_positional_and_keyword() -> None:
    """H2: mock_batch_delete accepts offer_ids both keyword and positional without duplicate kwargs."""
    tracker = CallTracker()
    client = make_mock_client(
        tracker,
        batch_responses=lambda *a, offer_ids, **k: {"n": len(offer_ids)},
    )
    r1 = await client.batch_delete_offers_v2(["a", "b"])
    assert r1 == {"n": 2}
    r2 = await client.batch_delete_offers_v2(offer_ids=["a"])
    assert r2 == {"n": 1}
    assert client._delete_calls[0]["kwargs"]["offer_ids"] == ["a", "b"]
    assert client._delete_calls[1]["kwargs"]["offer_ids"] == ["a"]


@pytest.mark.asyncio
async def test_helper_dict_batch_response_repeats_for_every_call() -> None:
    """H3: dict batch_responses is returned repeatedly for every delete call."""
    tracker = CallTracker()
    resp = {"status": "ok", "repeated": True}
    client = make_mock_client(tracker, batch_responses=resp)
    r1 = await client.batch_delete_offers_v2(["o1"])
    r2 = await client.batch_delete_offers_v2(["o2"])
    assert r1 == resp
    assert r2 == resp
