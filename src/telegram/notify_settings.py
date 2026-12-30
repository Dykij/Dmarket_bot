"""
notify_settings.py — настройки уведомлений владельца: выключатели отчётов и тихие часы.

Хранятся в data/notify_settings.json (каталог — DMARKET_DATA_DIR, как у базы).

- reports: какие плановые отчёты слать (hourly, cron, daily, weekly);
- quiet: тихие часы. В них информационные сообщения приходят без звука
  (disable_notification), а не теряются. Ошибки и аварии звука не лишаются никогда.
- utc_offset: часовой пояс владельца в часах от UTC, чтобы тихие часы совпадали с его временем.

Файл читается при каждом обращении: он маленький, а записи редкие.
Порча файла не роняет процесс: берутся значения по умолчанию, в лог пишется предупреждение.
"""

from __future__ import annotations

import json
import logging
import os
import time
from dataclasses import dataclass, field
from pathlib import Path

from src.utils.data_dir import get_data_dir

logger = logging.getLogger("TelegramNotifySettings")

REPORT_TYPES = ("hourly", "cron", "daily", "weekly")
FILE_NAME = "notify_settings.json"


@dataclass
class NotifySettings:
    reports: dict[str, bool] = field(default_factory=lambda: dict.fromkeys(REPORT_TYPES, True))
    quiet_from: int | None = None  # час 0–23 по местному времени владельца
    quiet_to: int | None = None  # час 0–23, не включается
    utc_offset: int = 0  # от -12 до +14

    def report_enabled(self, report_type: str) -> bool:
        return self.reports.get(report_type, True)

    def is_quiet(self, now: float | None = None) -> bool:
        if self.quiet_from is None or self.quiet_to is None:
            return False
        utc_hour = time.gmtime(now if now is not None else time.time()).tm_hour
        local_hour = (utc_hour + self.utc_offset) % 24
        start, end = self.quiet_from, self.quiet_to
        if start == end:
            return False
        if start < end:  # например 09–17
            return start <= local_hour < end
        return local_hour >= start or local_hour < end  # через полночь, например 23–07


def settings_path() -> Path:
    return get_data_dir() / FILE_NAME


def load(path: Path | None = None) -> NotifySettings:
    path = path or settings_path()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return NotifySettings()
    except (OSError, ValueError) as e:
        logger.warning("notify settings unreadable, defaults used: %s", type(e).__name__)
        return NotifySettings()
    settings = NotifySettings()
    reports = raw.get("reports", {}) if isinstance(raw, dict) else {}
    for key in REPORT_TYPES:
        if isinstance(reports.get(key), bool):
            settings.reports[key] = reports[key]
    qf, qt = raw.get("quiet_from"), raw.get("quiet_to")
    if isinstance(qf, int) and isinstance(qt, int) and 0 <= qf <= 23 and 0 <= qt <= 23:
        settings.quiet_from, settings.quiet_to = qf, qt
    off = raw.get("utc_offset", 0)
    if isinstance(off, int) and -12 <= off <= 14:
        settings.utc_offset = off
    return settings


def save(settings: NotifySettings, path: Path | None = None) -> None:
    path = path or settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {
        "reports": settings.reports,
        "quiet_from": settings.quiet_from,
        "quiet_to": settings.quiet_to,
        "utc_offset": settings.utc_offset,
    }
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def quiet_now() -> bool:
    """True, если сейчас тихие часы. Ошибки чтения не мешают отправке: тогда звук остаётся."""
    try:
        return load().is_quiet()
    except Exception:
        return False
