"""
buy_intents.py — журнал намерений покупки (таблица buy_intents).

Зачем: бот записывает покупку в базу только после ответа DMarket. Если процесс
остановили во время запроса, покупка пропадает из учёта. Теперь перед запросом
пишется строка со статусом 'sent'; после ответа она закрывается как
'answered' (покупка записана), 'refused' (запрос не ушёл или отклонён) или
'unknown' (ответ потерян, покупка записана как ожидающая). Строка 'sent', оставшаяся
после перезапуска, означает: исход неизвестен.

Таблица аддитивная: старые строки никогда не меняются миграцией.
"""

from __future__ import annotations

import json
from typing import Any

from src.db.db_lock import with_db_lock
from src.db.db_retry import with_db_retry
from src.utils import clock

INTENT_STATUSES = ("sent", "answered", "refused", "unknown")  # sent = открыто


class _BuyIntentsMixin:
    """Mixed into PriceHistoryDB (core.py). Uses self.state_conn and self._db_lock."""

    state_conn: Any  # sqlite3.Connection

    @with_db_retry(operation_name="record_buy_intent")
    @with_db_lock
    def record_buy_intent(self, purchases: list[dict[str, Any]]) -> int:
        """Записывает покупки до запроса. Возвращает id намерения.

        Ошибка записи поднимается наружу: при ней покупка не отправляется.
        purchases: dict с ключами title, base_price, item_id, is_rare; offer_attr_id необязателен.
        """
        payload = json.dumps(
            [
                {
                    "title": str(p["title"]),
                    "base_price": float(p["base_price"]),
                    "item_id": str(p["item_id"]),
                    "offer_attr_id": str(p.get("offer_attr_id") or ""),
                    "is_rare": bool(p.get("is_rare", False)),
                }
                for p in purchases
            ],
            ensure_ascii=False,
        )
        with self.state_conn:
            cursor = self.state_conn.execute(
                "INSERT INTO buy_intents (created_at, status, payload) VALUES (?, 'sent', ?)",
                (clock.now_ts(), payload),
            )
        return int(cursor.lastrowid)

    @with_db_retry(operation_name="close_buy_intent")
    @with_db_lock
    def close_buy_intent(self, intent_id: int, status: str) -> None:
        """Закрывает намерение. Закрывается только открытое ('sent'); повтор ничего не меняет.

        status: 'answered', 'refused' или 'unknown' (вызывающий передаёт только эти значения).
        """
        with self.state_conn:
            self.state_conn.execute(
                "UPDATE buy_intents SET status = ?, closed_at = ? WHERE id = ? AND status = 'sent'",
                (status, clock.now_ts(), intent_id),
            )

    @with_db_lock
    def open_buy_intents(self) -> list[dict[str, Any]]:
        """Намерения, оставшиеся открытыми: исход неизвестен (процесс остановили во время запроса)."""
        rows = self.state_conn.execute(
            "SELECT id, created_at, payload FROM buy_intents WHERE status = 'sent' ORDER BY id"
        ).fetchall()
        return [
            {
                "id": int(r["id"]),
                "created_at": float(r["created_at"]),
                "purchases": json.loads(r["payload"]),
            }
            for r in rows
        ]

    @with_db_lock
    def count_buys_since(self, since: float, titles: list[str]) -> dict[str, int]:
        """Сколько покупок (не DRY_RUN) по каждому названию уже записано с момента `since`.

        Нужна сверке открытого намерения: строки, записанные до остановки, не записываются второй раз.
        """
        if not titles:
            return {}
        marks = ",".join("?" for _ in titles)
        rows = self.state_conn.execute(
            f"SELECT hash_name, COUNT(*) AS n FROM virtual_inventory "
            f"WHERE acquired_at >= ? AND simulated = 0 AND hash_name IN ({marks}) GROUP BY hash_name",
            (since, *titles),
        ).fetchall()
        return {str(r["hash_name"]): int(r["n"]) for r in rows}
