"""
error_log.py — последние ошибки процесса для команды /errors.

Логовый обработчик хранит последние записи уровня ERROR и выше в памяти,
чтобы владелец мог посмотреть их в Telegram, не заходя на сервер.

Границы:
- хранится только то, что прошло через logging с этого запуска процесса;
- записи пишутся в память, на диск не сохраняются;
- токен Telegram в тексте заменяется заглушкой (тот же приём, что в notifier).
"""

from __future__ import annotations

import logging
import re
import time
from collections import deque
from dataclasses import dataclass

MAX_KEPT = 20
MAX_TEXT = 300

# Токен бота выглядит как «123456789:AA…»; в тексте ошибки он не должен попасть в панель.
_TOKEN_RE = re.compile(r"\d{6,}:[A-Za-z0-9_-]{20,}")


@dataclass(frozen=True)
class ErrorRecord:
    at: float  # unix time
    logger: str
    level: str
    text: str


def redact(text: str) -> str:
    return _TOKEN_RE.sub("<токен скрыт>", text)


class RecentErrorsHandler(logging.Handler):
    """Складывает последние ERROR и CRITICAL записи в кольцевой буфер."""

    def __init__(self, capacity: int = MAX_KEPT) -> None:
        super().__init__(level=logging.ERROR)
        self._records: deque[ErrorRecord] = deque(maxlen=capacity)

    def emit(self, record: logging.LogRecord) -> None:
        try:
            message = record.getMessage()
            if record.exc_info and record.exc_info[0] is not None:
                message = f"{message} ({record.exc_info[0].__name__})"
            text = redact(" ".join(message.split()))[:MAX_TEXT]
            self._records.append(
                ErrorRecord(
                    at=record.created,
                    logger=record.name,
                    level=record.levelname,
                    text=text,
                )
            )
        except Exception:  # обработчик логов не должен ронять процесс
            self.handleError(record)

    def recent(self, limit: int = 10) -> list[ErrorRecord]:
        """Самые новые записи первыми."""
        return list(self._records)[::-1][:limit]


_handler: RecentErrorsHandler | None = None


def install() -> RecentErrorsHandler:
    """Подключает обработчик к корневому логгеру один раз за процесс."""
    global _handler
    if _handler is None:
        _handler = RecentErrorsHandler()
        logging.getLogger().addHandler(_handler)
    return _handler


def get_handler() -> RecentErrorsHandler | None:
    return _handler


def format_age(at: float, now: float | None = None) -> str:
    seconds = max(0, int((now if now is not None else time.time()) - at))
    if seconds < 60:
        return f"{seconds} с назад"
    if seconds < 3600:
        return f"{seconds // 60} мин назад"
    return f"{seconds // 3600} ч назад"
