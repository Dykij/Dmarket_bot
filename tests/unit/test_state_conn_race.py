"""Concurrency regression tests for PriceHistoryDB.state_conn.

Bug: daily briefing (asyncio.to_thread) and Telegram commands (event loop) used state_conn without
_db_lock while the trading cycle used it through run_in_thread: InterfaceError, None rows and
silently wrong row counts.
"""

from __future__ import annotations

import asyncio
import inspect
from collections.abc import Iterator
from pathlib import Path

import pytest

from src.db.price_history.core import PriceHistoryDB

ITEMS = 30
BUY = 10.0


@pytest.fixture
def db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[PriceHistoryDB]:
    monkeypatch.setenv("DMARKET_DATA_DIR", str(tmp_path))
    database = PriceHistoryDB()
    for i in range(ITEMS):
        database.add_virtual_item(f"Item {i}", BUY)
    yield database
    database.state_conn.close()
    database.history_conn.close()


async def test_unlocked_callers_do_not_race_with_the_trading_cycle(db: PriceHistoryDB) -> None:
    errors: list[str] = []
    wrong: list[object] = []

    def _check(label: str, got: object, want: object) -> None:
        if got != want:
            wrong.append((label, got))

    async def _guard(label: str, step) -> None:
        for _ in range(400):
            try:
                await step()
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{label}: {type(exc).__name__}: {exc}")

    async def _cycle() -> None:
        equity = await db.run_in_thread(db.get_total_equity, 100.0)
        _check("cycle equity", equity["assets"], ITEMS * BUY)
        rows = await db.run_in_thread(db.get_virtual_inventory, "idle")
        _check("cycle inventory", len(rows), ITEMS)

    async def _briefing() -> None:
        equity = await asyncio.to_thread(db.get_total_equity, 100.0)
        _check("briefing equity", equity["assets"], ITEMS * BUY)

    async def _telegram() -> None:
        _check("telegram inventory", len(db.get_virtual_inventory("idle")), ITEMS)
        await asyncio.sleep(0)

    async def _writer() -> None:
        await asyncio.to_thread(db.log_decision, "Item 0", "skip", "race test")

    await asyncio.gather(
        *(_guard("cycle", _cycle) for _ in range(3)),
        *(_guard("briefing", _briefing) for _ in range(3)),
        _guard("telegram", _telegram),
        _guard("writer", _writer),
    )

    assert errors == [], f"{len(errors)} errors: {errors[:5]}"
    assert wrong == [], f"{len(wrong)} wrong results: {wrong[:5]}"
    logged = db.execute_and_fetchone("SELECT COUNT(*) AS n FROM decision_logs")
    assert logged is not None and logged["n"] == 400


# Own connection handling: run_in_thread machinery, start-up schema work and process exit.
_NOT_LOCKED = {"__init__", "_init_schemas", "_safe_alter_add_column", "close"}


def _connection_methods() -> list[str]:
    names = []
    for name, fn in inspect.getmembers(PriceHistoryDB, inspect.isfunction):
        code = inspect.unwrap(fn).__code__
        if name not in _NOT_LOCKED and {"state_conn", "history_conn"} & set(code.co_names):
            names.append(name)
    return names


def test_connection_methods_are_found() -> None:
    assert {"get_total_equity", "log_decision", "record_prices_batch", "optimize"} <= set(_connection_methods())


@pytest.mark.parametrize("name", _connection_methods())
def test_every_method_takes_the_db_lock(db: PriceHistoryDB, name: str) -> None:
    """A new method that touches a connection without _db_lock must fail here."""

    class _Probe:
        """Records whether the lock was held at every access to a connection."""

        def __init__(self) -> None:
            self.held: list[bool] = []

        def __getattr__(self, attr: str) -> object:
            self.held.append(db._db_lock._is_owned())  # type: ignore[attr-defined]
            raise _Stop

        def __enter__(self) -> None:
            self.held.append(db._db_lock._is_owned())  # type: ignore[attr-defined]
            raise _Stop

        def __exit__(self, *_: object) -> None:
            return None

    class _Stop(Exception):
        pass

    samples: dict[str, object] = {
        "prices": [("Item", 1.0, "dmarket")],
        "trades": [{"price": 1.0, "date": "1"}],
        "items": [{"title": "Item", "fee_rate": 0.02}],
        "query": "SELECT 1",
        "purchases": [{"title": "Item", "base_price": 1.0, "item_id": "x", "is_rare": False}],
    }
    fn = getattr(db, name)
    args = {
        p.name: samples.get(p.name, "1" if "str" in str(p.annotation) else 1)
        for p in inspect.signature(fn).parameters.values()
        if p.default is inspect.Parameter.empty
    }
    probe = _Probe()
    real = db.state_conn, db.history_conn
    db.state_conn = db.history_conn = probe  # type: ignore[assignment]
    try:
        try:
            fn(**args)
        except _Stop:
            pass
    finally:
        db.state_conn, db.history_conn = real
    assert probe.held, f"{name}: the connection was not reached, fix the sample arguments"
    assert all(probe.held), f"{name} uses a connection without _db_lock"


async def test_nested_locked_calls_do_not_deadlock(db: PriceHistoryDB) -> None:
    equity = await asyncio.wait_for(db.run_in_thread(db.get_total_equity, 1.0), timeout=2.0)
    assert equity["count"] == ITEMS
    await asyncio.wait_for(db.run_in_thread(db.mark_reverted, "asset-1"), timeout=2.0)
    assert db.is_known_item("asset-1")
