"""Shared helpers of the test_validations family of tests."""

from __future__ import annotations

from src.core.target_sniping import validations as _val_mod


def _set_config(attr, value):
    """Temporarily set a Config attribute."""
    original = getattr(_val_mod.Config, attr)
    setattr(_val_mod.Config, attr, value)
    return original
