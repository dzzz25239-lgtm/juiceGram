"""Тесты обёртки над Telethon без подключения к сети."""

from __future__ import annotations

import pytest

from juicegram.config import Config
from juicegram.telegram import TelegramService, describe_error


@pytest.fixture
def config(tmp_path, monkeypatch):
    monkeypatch.setenv("JUICEGRAM_CONFIG_DIR", str(tmp_path))
    return Config(api_id=12345, api_hash="0" * 32, phone="+79990000000")


def test_client_accepts_our_arguments(config) -> None:
    """Ловит несовместимость с новыми версиями Telethon (например, убранный аргумент)."""
    client = TelegramService(config)._make_client()
    assert client.api_id == 12345


def test_describe_error_is_readable() -> None:
    assert describe_error(TimeoutError()) == "TimeoutError"
