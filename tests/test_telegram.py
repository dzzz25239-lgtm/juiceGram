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
    monkeypatch.setenv("JUICEGRAM_CACHE_DIR", str(tmp_path / "cache"))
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


class FakeClient:
    """Минимальная замена Telethon: запоминает вызовы и пишет файл-картинку."""

    def __init__(self, message=None) -> None:
        self.message = message
        self.sent: list[tuple] = []
        self.downloads = 0

    def is_connected(self) -> bool:
        return True

    async def get_messages(self, entity, ids=None):
        return self.message

    async def send_file(self, entity, path, **kwargs):
        self.sent.append((entity, path, kwargs))
        return "sent"

    async def download_media(self, message, file=None, thumb=None):
        self.downloads += 1
        from PIL import Image

        Image.new("RGB", (20, 10), (30, 60, 90)).save(file)
        return file


@pytest.mark.asyncio
async def test_send_file_passes_caption_and_reply(config, tmp_path) -> None:
    from pathlib import Path

    service = TelegramService(config)
    client = FakeClient()
    service.client = client
    service._entities[1] = object()
    path = Path(tmp_path) / "файл.txt"
    path.write_text("данные", encoding="utf-8")
    seen: list[tuple[int, int]] = []

    async def progress(done: int, total: int) -> None:
        seen.append((done, total))

    await service.send_file(1, path, caption="подпись", reply_to=7, progress=progress)

    assert client.sent[0][0] is service._entities[1]
    assert client.sent[0][1] == str(path)
    assert client.sent[0][2]["caption"] == "подпись"
    assert client.sent[0][2]["reply_to"] == 7
    assert client.sent[0][2]["progress_callback"] is progress


@pytest.mark.asyncio
async def test_download_media_uses_cache(config) -> None:
    from types import SimpleNamespace

    photo = SimpleNamespace(id=1)
    message = SimpleNamespace(
        id=5,
        chat_id=1,
        media=types.MessageMediaPhoto(photo=photo),
        file=None,
    )
    service = TelegramService(config)
    client = FakeClient(message)
    service.client = client
    service._entities[1] = object()

    first = await service.download_media(1, 5)
    assert first is not None
    assert first.is_file()
    assert client.downloads == 1

    second = await service.download_media(1, 5)
    assert second == first
    assert client.downloads == 1
