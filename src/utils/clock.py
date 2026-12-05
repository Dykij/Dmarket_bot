"""Единый подменяемый источник времени для торгового контура и бэктеста.

Контракт без подмены (живой режим):
- ``now_ts()`` -> ``time.time()`` (вызывается в момент обращения без кэширования ссылки,
  чтобы ``patch("time.time")`` в тестах продолжал действовать).
- ``monotonic_ts()`` -> ``time.monotonic()``.
- ``now_utc()`` -> ``datetime.now(timezone.utc)`` (aware UTC).
- ``now_local()`` -> ``datetime.now()`` (naive local).
- ``today_date()`` -> ``date.today()``.

Использование в бэктесте:
- ``set_now(ts)`` / ``clear()`` — пошаговое задание/сброс модельного времени (Unix-секунды).
- ``frozen(ts)`` — контекстный менеджер, восстанавливающий предыдущее состояние
  при выходе (включая вложенные вызовы и исключения).
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime, timezone

_override_ts: float | None = None


def now_ts() -> float:
    """Текущее время в Unix-секундах (или подставленное для бэктеста)."""
    if _override_ts is not None:
        return _override_ts
    return time.time()


def monotonic_ts() -> float:
    """Монотонное время в секундах (или подставленное при подмене)."""
    if _override_ts is not None:
        return _override_ts
    return time.monotonic()


def now_utc() -> datetime:
    """Текущее aware UTC datetime (или из подставленного timestamp)."""
    if _override_ts is not None:
        return datetime.fromtimestamp(_override_ts, timezone.utc)
    return datetime.now(timezone.utc)


def now_local() -> datetime:
    """Текущее naive local datetime (или из подставленного timestamp)."""
    if _override_ts is not None:
        return datetime.fromtimestamp(_override_ts)
    return datetime.now()


def today_date() -> date:
    """Текущая локальная дата (или дата подставленного локального времени)."""
    if _override_ts is not None:
        return now_local().date()
    return date.today()


def set_now(ts: float) -> None:
    """Установить подставное время (Unix-секунды) для пошагового бэктеста."""
    global _override_ts
    _override_ts = float(ts)


def clear() -> None:
    """Сбросить подставное время и вернуться к системным часам."""
    global _override_ts
    _override_ts = None


@contextmanager
def frozen(ts: float) -> Iterator[None]:
    """Временно зафиксировать время и восстановить предыдущее при выходе."""
    global _override_ts
    prev = _override_ts
    _override_ts = float(ts)
    try:
        yield
    finally:
        _override_ts = prev
