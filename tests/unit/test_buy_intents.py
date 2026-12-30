# ruff: noqa: F811  (pytest fixtures imported from the helpers module)
"""Намерение покупки пишется до запроса и закрывается при любом исходе (реальная SQLite, заглушка клиента)."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest

from src.config import Config
from src.core.target_sniping.resale_results import _is_unknown_outcome
from src.core.target_sniping.scheduler import _SchedulerMixin
from tests.unit.test_lost_answers_and_reverts import (  # noqa: F401  (fixtures и помощники)
    TITLE,
    _Bot,
    _candidate,
    _dm,
    _http,
    _rows,
    db,
    trades,
)


class CircuitOpenError(Exception):
    """Имя совпадает с исключением клиента: бот узнаёт его по имени типа."""


def _intents(db) -> list[tuple[str, str]]:
    return [tuple(r) for r in db.state_conn.execute("SELECT status, payload FROM buy_intents ORDER BY id")]


async def _run(bot) -> float:
    return await bot._execute_instant_buys(instant_buys=[_candidate()], current_balance=100.0, game_id="a8db")


async def test_intent_is_written_before_the_request_and_closed_as_answered(db, monkeypatch) -> None:
    monkeypatch.setattr(Config, "DRY_RUN", False)
    bot = _Bot([_candidate()])
    seen_before_request: list[list[str]] = []

    async def buy_items(payloads):
        seen_before_request.append([s for s, _ in _intents(db)])
        return {"status": "Completed", "orderId": "o", "txId": "t", "dmOffersStatus": {"off-9": {"started": True}}}

    bot.client.buy_items = AsyncMock(side_effect=buy_items)
    await _run(bot)
    assert seen_before_request == [["sent"]]  # при запросе строка уже есть
    assert [s for s, _ in _intents(db)] == ["answered"]


async def test_a_failed_intent_write_means_no_request(db, monkeypatch) -> None:
    monkeypatch.setattr(Config, "DRY_RUN", False)
    bot = _Bot([_candidate()])
    bot.client.buy_items = AsyncMock(return_value={})
    monkeypatch.setattr(db, "record_buy_intent", MagicMock(side_effect=OSError("disk full")))
    with pytest.raises(OSError):
        await _run(bot)
    bot.client.buy_items.assert_not_awaited()
    assert _rows(db) == []


@pytest.mark.parametrize("error", [_dm(400), _http(429)])
async def test_a_refusal_closes_the_intent_as_refused(db, monkeypatch, error) -> None:
    monkeypatch.setattr(Config, "DRY_RUN", False)
    bot = _Bot([_candidate()])
    bot.client.buy_items = AsyncMock(side_effect=error)
    with pytest.raises(type(error)):
        await _run(bot)
    assert [s for s, _ in _intents(db)] == ["refused"]
    assert _rows(db) == []


async def test_a_lost_answer_closes_the_intent_as_unknown_and_keeps_the_price(db, monkeypatch) -> None:
    monkeypatch.setattr(Config, "DRY_RUN", False)
    bot = _Bot([_candidate()])
    bot.client.buy_items = AsyncMock(side_effect=TimeoutError())
    with pytest.raises(TimeoutError):
        await _run(bot)
    assert [s for s, _ in _intents(db)] == ["unknown"]
    assert [(r["status"], r["buy_price"]) for r in _rows(db)] == [("pending", 7.5)]


async def test_circuit_open_is_refused_by_type_not_by_text(db, monkeypatch) -> None:
    monkeypatch.setattr(Config, "DRY_RUN", False)
    bot = _Bot([_candidate()])
    bot.client.buy_items = AsyncMock(side_effect=CircuitOpenError("breaker open"))
    assert await _run(bot) == 0.0
    assert [s for s, _ in _intents(db)] == ["refused"]
    assert _rows(db) == []


async def test_text_that_mentions_a_circuit_does_not_hide_an_unknown_outcome(db, monkeypatch) -> None:
    """Раньше любая ошибка со словом «circuit» считалась отказом без записи. Теперь только тип исключения."""
    monkeypatch.setattr(Config, "DRY_RUN", False)
    bot = _Bot([_candidate()])
    bot.client.buy_items = AsyncMock(side_effect=TimeoutError("circuit of the network is slow"))
    with pytest.raises(TimeoutError):
        await _run(bot)
    assert [(r["status"], r["buy_price"]) for r in _rows(db)] == [("pending", 7.5)]


async def test_an_unreadable_answer_is_recorded_as_unknown(db, monkeypatch) -> None:
    monkeypatch.setattr(Config, "DRY_RUN", False)
    bot = _Bot([_candidate()])
    bot.client.buy_items = AsyncMock(return_value={"status": "Completed"})
    bot._parse_buy_response = MagicMock(side_effect=ValueError("answer has no offers"))
    with pytest.raises(ValueError):
        await _run(bot)
    assert [s for s, _ in _intents(db)] == ["unknown"]
    assert [(r["status"], r["buy_price"]) for r in _rows(db)] == [("pending", 7.5)]


async def test_a_buy_left_open_by_a_stop_is_recorded_before_the_next_buy(db, monkeypatch) -> None:
    monkeypatch.setattr(Config, "DRY_RUN", False)
    # Процесс остановили во время запроса: строка 'sent' осталась
    db.record_buy_intent([{"title": TITLE, "base_price": 7.5, "item_id": "off-old", "is_rare": False}])
    bot = _Bot([_candidate()])
    bot.client.buy_items = AsyncMock(return_value={"status": "Completed", "dmOffersStatus": {}})
    await _run(bot)
    assert [s for s, _ in _intents(db)] == ["unknown", "answered"]
    pending = [r for r in _rows(db) if r["status"] == "pending"]
    assert [(r["hash_name"], r["buy_price"]) for r in pending] == [(TITLE, 7.5)]
    assert "off-old" in bot._permanent_failures


async def test_dry_run_writes_no_intent(db, monkeypatch) -> None:
    monkeypatch.setattr(Config, "DRY_RUN", True)
    bot = _Bot([_candidate()])
    bot.client.buy_items = AsyncMock(return_value={})
    await _run(bot)
    assert _intents(db) == []


async def test_a_stop_after_the_rows_were_written_does_not_record_the_buy_twice(db, monkeypatch) -> None:
    monkeypatch.setattr(Config, "DRY_RUN", False)
    db.record_buy_intent([{"title": TITLE, "base_price": 7.5, "item_id": "off-9", "is_rare": False}])
    db.add_virtual_item(TITLE, 7.5, status="idle")  # прошлый запуск успел записать покупку
    bot = _Bot([_candidate()])
    await _SchedulerMixin.recover_open_buy_intents(bot)
    assert [(r["status"], r["buy_price"]) for r in _rows(db)] == [("idle", 7.5)]
    assert [s for s, _ in _intents(db)] == ["answered"]


async def test_a_stop_after_the_pending_row_does_not_record_it_twice(db, monkeypatch) -> None:
    monkeypatch.setattr(Config, "DRY_RUN", False)
    db.record_buy_intent([{"title": TITLE, "base_price": 7.5, "item_id": "off-9", "is_rare": False}])
    db.add_virtual_item(TITLE, 7.5, status="pending")  # ожидающая строка уже записана (неизвестный исход)
    bot = _Bot([_candidate()])
    await _SchedulerMixin.recover_open_buy_intents(bot)
    assert [(r["status"], r["buy_price"]) for r in _rows(db)] == [("pending", 7.5)]


async def test_startup_recovery_keeps_an_open_buy_as_pending_once(db, monkeypatch) -> None:
    monkeypatch.setattr(Config, "DRY_RUN", False)
    db.record_buy_intent([{"title": TITLE, "base_price": 7.5, "item_id": "off-9", "is_rare": False}])
    bot = _Bot([_candidate()])
    await _SchedulerMixin.recover_open_buy_intents(bot)
    await _SchedulerMixin.recover_open_buy_intents(bot)  # второй старт: намерение уже закрыто
    assert [(r["status"], r["buy_price"]) for r in _rows(db)] == [("pending", 7.5)]
    assert [s for s, _ in _intents(db)] == ["unknown"]


async def test_startup_recovery_does_nothing_in_dry_run(db, monkeypatch) -> None:
    monkeypatch.setattr(Config, "DRY_RUN", True)
    db.record_buy_intent([{"title": TITLE, "base_price": 7.5, "item_id": "off-9", "is_rare": False}])
    bot = _Bot([_candidate()])
    await _SchedulerMixin.recover_open_buy_intents(bot)
    assert [s for s, _ in _intents(db)] == ["sent"]
    assert _rows(db) == []


@pytest.mark.parametrize(
    ("exc", "unknown"),
    [
        (_http(302), True),  # ответ 3xx: запрос могла обработать
        (_http(400), True),  # ответ, который aiohttp не смог прочитать
        (_http(503), True),
        (_dm(400), False),  # читаемый отказ DMarket
        (UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid start byte"), True),
        (ValueError("x"), False),
    ],
)
def test_unknown_outcome_classification(exc, unknown) -> None:
    assert _is_unknown_outcome(exc) is unknown
