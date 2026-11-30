"""Shared test setup: every test starts with the default settings from config.py,
even if a settings.json from the web console exists on this computer."""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config  # noqa: E402


@pytest.fixture(autouse=True)
def default_settings(monkeypatch):
    for name, value in config.DEFAULTS.items():
        monkeypatch.setattr(config, name, list(value) if isinstance(value, list) else value)
