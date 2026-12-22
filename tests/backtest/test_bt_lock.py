"""O6/P4 (2026-12-08): backtest/requirements-bt.lock pins exact versions consistent with requirements."""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
LINE_RE = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)==([^\s;]+)$")


def _norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _lock() -> dict[str, str]:
    pins: dict[str, str] = {}
    for raw in (
        (REPO_ROOT / "backtest" / "requirements-bt.lock").read_text(encoding="utf-8").splitlines()
    ):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        m = LINE_RE.match(line)
        assert m, f"not an exact pin: {line!r}"
        assert _norm(m.group(1)) not in pins, f"duplicate: {line!r}"
        pins[_norm(m.group(1))] = m.group(2)
    return pins


def test_lock_is_exact_and_covers_requirements() -> None:
    """Каждая строка — точная версия; набор пакетов lock = requirements*.txt, точные пины совпадают."""
    pins = _lock()
    required: set[str] = set()
    for req_file in ("requirements.txt", "requirements-dev.txt"):
        for raw in (REPO_ROOT / req_file).read_text(encoding="utf-8").splitlines():
            line = raw.split("#", 1)[0].strip()
            if not line or line.startswith("-"):
                continue
            m = re.match(
                r"^([A-Za-z0-9][A-Za-z0-9._-]*)(\[[^\]]*\])?\s*(==|>=|<=|~=|<|>)?\s*([^\s;,]*)",
                line,
            )
            assert m, line
            name = _norm(m.group(1))
            assert name in pins, f"{req_file}: {name} not in lock"
            required.add(name)
            if m.group(3) == "==":
                assert pins[name] == m.group(4), (
                    f"{req_file}: {name} {m.group(4)} != lock {pins[name]}"
                )
    assert set(pins) == required, f"only in lock: {sorted(set(pins) - required)}"
