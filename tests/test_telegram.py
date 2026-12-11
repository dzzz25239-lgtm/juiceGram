"""Тесты обёртки над Telethon без подключения к сети."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from telethon.tl import types

from juicegram.config import Config
from juicegram.telegram import TelegramService, describe_error, describe_user_status


@pytest.fixture
def config(tmp_path, monkeypatch):
    monkeypatch.setenv("JUICEGRAM_CONFIG_DIR", str(tmp_path))
    return Config(api_id=12345, api_hash="0" * 32, phone="+79990000000")


def test_client_accepts_our_arguments(config) -> None:
    """Ловит несовместимость с новыми версиями Telethon (например, убранный аргумент)."""
    client = TelegramService(config)._make_client()
    assert client.api_id == 12345


def test_describe_error_is_readable() -> None:
    assert describe_error(TimeoutError()) == (
        "Telegram не отвечает. Проверьте интернет и попробуйте ещё раз"
    )


def test_status_online_and_recent() -> None:
    assert describe_user_status(types.UserStatusOnline(datetime.now())) == "в сети"
    assert describe_user_status(types.UserStatusRecently()) == "был(а) недавно"
    assert describe_user_status(types.UserStatusLastWeek()) == "был(а) на этой неделе"
    assert describe_user_status(types.UserStatusLastMonth()) == "был(а) в этом месяце"
    assert describe_user_status(None) == ""


def test_status_offline_has_seconds() -> None:
    now = datetime.now().astimezone().replace(microsecond=0)
    today = now.replace(hour=13, minute=57, second=7)
    yesterday = (now - timedelta(days=1)).replace(hour=13, minute=57, second=7)
    old = datetime(2020, 1, 2, 13, 57, 7, tzinfo=now.tzinfo)

    assert describe_user_status(types.UserStatusOffline(was_online=today)) == (
        "был(а) в 13:57:07"
    )
    assert describe_user_status(types.UserStatusOffline(was_online=yesterday)) == (
        "был(а) вчера в 13:57:07"
    )
    assert describe_user_status(types.UserStatusOffline(was_online=old)) == (
        "был(а) 02.01.2020 в 13:57:07"
    )
