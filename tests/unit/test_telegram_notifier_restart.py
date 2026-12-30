"""Неотправленные уведомления переживают перезапуск процесса."""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any

from src.telegram import notifier as notifier_mod
from src.telegram.notifier import _TelegramNotifier


class _Session:
    closed = False

    def __init__(self) -> None:
        self.texts: list[str] = []

    def post(self, _url: str, json: dict[str, Any]) -> Any:
        self.texts.append(json["text"])
        return _Ok()

    async def close(self) -> None:
        self.closed = True


class _Ok:
    status = 200

    async def text(self) -> str:
        return "{}"

    async def __aenter__(self) -> _Ok:
        return self

    async def __aexit__(self, *_: object) -> None:
        return None


def _enabled(path, session=None) -> _TelegramNotifier:
    n = _TelegramNotifier(queue_path=path)
    n._token, n._chat_id, n._enabled = "1:t", "1", True
    n.THROTTLE_S = dict.fromkeys(n.THROTTLE_S, 0.01)
    n._session = session  # type: ignore[assignment]
    return n


async def test_held_messages_survive_a_restart_and_are_sent_once(tmp_path) -> None:
    path = tmp_path / "queue.json"
    first = _enabled(path, _Session())
    first._cb_opened_at = time.time()  # выключатель открыт: сообщения копятся в очереди
    await first.buy("AK-47 | Redline", 1.0, 2.0)
    await first.buy("M4A4 | Howl", 3.0, 4.0)
    assert json.loads(path.read_text(encoding="utf-8"))["pending"]["info"]  # на диске

    session = _Session()
    second = _enabled(path, session)  # новый процесс
    assert second.restore_queue() == 2
    await second.start_pending()
    await asyncio.wait_for(asyncio.gather(*second._flush_tasks.values()), timeout=3)
    joined = "\n".join(session.texts)
    assert "AK-47" in joined and "M4A4" in joined
    assert json.loads(path.read_text(encoding="utf-8"))["pending"] == {}  # после отправки пусто


def test_stale_queue_is_dropped(tmp_path) -> None:
    path = tmp_path / "queue.json"
    old = time.time() - notifier_mod.QUEUE_MAX_AGE_S - 60
    path.write_text(json.dumps({"saved_at": old, "pending": {"info": [["старое", "HTML", False]]}}), encoding="utf-8")
    assert _enabled(path).restore_queue() == 0


def test_damaged_queue_file_does_not_break_start(tmp_path) -> None:
    path = tmp_path / "queue.json"
    path.write_text("{broken", encoding="utf-8")
    assert _enabled(path).restore_queue() == 0


async def test_no_path_means_memory_only(tmp_path) -> None:
    n = _TelegramNotifier()  # как в прежних тестах: без файла
    n._hold("info", "текст", "HTML", False)
    assert not list(tmp_path.iterdir())
    assert n.restore_queue() == 0


async def test_a_batch_cut_off_during_the_send_is_kept_for_the_restart(tmp_path) -> None:
    path = tmp_path / "queue.json"
    first = _enabled(path, _Session())

    async def hang(*_a: object, **_k: object) -> None:
        await asyncio.Event().wait()  # отправка не заканчивается: процесс остановили

    first._post = hang  # type: ignore[method-assign]
    first._hold("info", "Покупка без ответа", "HTML", False)
    for _ in range(100):
        if first._inflight:
            break
        await asyncio.sleep(0.01)
    assert first._inflight
    assert json.loads(path.read_text(encoding="utf-8"))["inflight"]["info"][0] == "Покупка без ответа"
    for task in first._flush_tasks.values():
        task.cancel()
    await asyncio.gather(*first._flush_tasks.values(), return_exceptions=True)

    session = _Session()
    second = _enabled(path, session)  # новый процесс
    assert second.restore_queue() == 1
    await second.start_pending()
    await asyncio.wait_for(asyncio.gather(*second._flush_tasks.values()), timeout=3)
    assert any("Покупка без ответа" in text for text in session.texts)
    assert json.loads(path.read_text(encoding="utf-8"))["pending"] == {}
