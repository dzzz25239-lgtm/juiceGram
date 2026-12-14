"""Общие приспособления для тестов."""

from __future__ import annotations

import pytest


@pytest.fixture
def config_dir(tmp_path, monkeypatch):
    """Изолирует конфиг, сессию, кэш картинок и журнал во временной папке."""
    monkeypatch.setenv("JUICEGRAM_CONFIG_DIR", str(tmp_path))
    monkeypatch.setenv("JUICEGRAM_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.delenv("TELEGRAM_API_ID", raising=False)
    monkeypatch.delenv("TELEGRAM_API_HASH", raising=False)
    monkeypatch.delenv("TELEGRAM_PHONE", raising=False)
    return tmp_path
