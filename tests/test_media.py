"""Тесты вложений: размеры, подписи, распознавание и отрисовка картинок."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

from PIL import Image

from juicegram.media import format_size, is_image, media_label
from juicegram.telegram import MessageInfo, detect_media
from juicegram.ui.picture import render_image_blocks


def test_format_size() -> None:
    assert format_size(0) == "0 Б"
    assert format_size(1023) == "1023 Б"
    assert format_size(1024) == "1,0 КБ"
    assert format_size(1536) == "1,5 КБ"
    assert format_size(5 * 1024 * 1024) == "5,0 МБ"


def test_media_labels() -> None:
    assert media_label("photo") == "🖼 фото"
    assert media_label("video") == "🎬 видео"
    assert media_label("file", "документ.pdf", 2048) == "📎 документ.pdf (2,0 КБ)"
    assert media_label("other") == "вложение"


def test_is_image() -> None:
    assert is_image("photo") is True
    assert is_image("file", "photo.JPG") is True
    assert is_image("file", "scan", "image/png") is True
    assert is_image("file", "документ.pdf") is False
    assert is_image("video") is False


def test_media_message_is_not_empty() -> None:
    message = MessageInfo(
        id=1,
        chat_id=2,
        sender="Аня",
        text="",
        time="10:00",
        media_kind="photo",
    )
    assert message.is_empty is False


def test_detect_photo_media() -> None:
    photo = SimpleNamespace(
        id=1,
        access_hash=1,
        file_reference=b"",
        date=datetime.now(),
        sizes=[],
        dc_id=2,
    )
    # Настоящий тип нужен, чтобы отличить фото от документа.
    from telethon.tl import types

    kind, name, size, mime = detect_media(
        SimpleNamespace(
            media=types.MessageMediaPhoto(photo=photo),
            file=None,
        )
    )
    assert (kind, name, size, mime) == ("photo", "", 0, "")


def test_detect_document_media() -> None:
    from telethon.tl import types

    document = types.Document(
        id=1,
        access_hash=1,
        file_reference=b"",
        date=datetime.now(),
        mime_type="image/png",
        size=1234,
        dc_id=2,
        attributes=[types.DocumentAttributeFilename(file_name="кот.png")],
    )
    fake_file = SimpleNamespace(name="кот.png", size=1234, mime_type="image/png")
    kind, name, size, mime = detect_media(
        SimpleNamespace(
            media=types.MessageMediaDocument(document=document),
            file=fake_file,
            sticker=None,
            gif=None,
            video_note=None,
            video=None,
            voice=None,
            audio=None,
        )
    )
    assert kind == "file"
    assert name == "кот.png"
    assert size == 1234
    assert mime == "image/png"


def test_render_image_blocks(tmp_path: Path) -> None:
    path = tmp_path / "picture.png"
    Image.new("RGB", (80, 40), (200, 30, 30)).save(path)

    lines = render_image_blocks(path, 20, 10)

    assert 1 <= len(lines) <= 10
    assert all(len(line.plain) == 20 for line in lines)
    assert "▀" in lines[0].plain
    assert any(span.style is not None and span.style.color for span in lines[0].spans)
