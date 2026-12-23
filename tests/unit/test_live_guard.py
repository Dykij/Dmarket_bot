"""The live-trading guard works for both entry points: `python -m src` and the panel."""

import os

import pytest

from src.config import Config
from src.telegram.control_bot import bot as panel_bot
from src.utils.live_guard import force_dry_run_outside_production


def _prepare(monkeypatch: pytest.MonkeyPatch, dry_run: bool, environment: str | None) -> None:
    monkeypatch.setattr(Config, "DRY_RUN", dry_run)
    monkeypatch.setenv("DRY_RUN", "true" if dry_run else "false")
    if environment is None:
        monkeypatch.delenv("ENVIRONMENT", raising=False)
    else:
        monkeypatch.setenv("ENVIRONMENT", environment)


def test_no_environment_forces_dry_run(monkeypatch: pytest.MonkeyPatch) -> None:
    _prepare(monkeypatch, False, None)
    assert force_dry_run_outside_production() is True
    assert Config.DRY_RUN is True
    assert os.environ["DRY_RUN"] == "true"


@pytest.mark.parametrize("environment", ["development", "Development", "dev", "staging", ""])
def test_not_production_forces_dry_run(monkeypatch: pytest.MonkeyPatch, environment: str) -> None:
    _prepare(monkeypatch, False, environment)
    assert force_dry_run_outside_production() is True
    assert Config.DRY_RUN is True
    assert os.environ["DRY_RUN"] == "true"


def test_production_keeps_live(monkeypatch: pytest.MonkeyPatch) -> None:
    _prepare(monkeypatch, False, "production")
    assert force_dry_run_outside_production() is False
    assert Config.DRY_RUN is False
    assert os.environ["DRY_RUN"] == "false"


def test_dry_run_true_unchanged(monkeypatch: pytest.MonkeyPatch) -> None:
    _prepare(monkeypatch, True, None)
    assert force_dry_run_outside_production() is False
    assert Config.DRY_RUN is True
    assert os.environ["DRY_RUN"] == "true"


async def test_panel_main_applies_guard(monkeypatch: pytest.MonkeyPatch) -> None:
    _prepare(monkeypatch, False, None)
    monkeypatch.setattr(panel_bot, "_TOKEN", None)
    await panel_bot.main()
    assert Config.DRY_RUN is True
    assert os.environ["DRY_RUN"] == "true"
