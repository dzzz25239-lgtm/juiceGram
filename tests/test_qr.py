"""Тесты отрисовки QR-кода и экрана входа по QR."""

from __future__ import annotations

import pytest
from textual.app import App
from textual.widgets import Button, Input, Static

from juicegram.ui.qr import QrScreen, render_qr


def test_render_qr_is_square_and_text_only() -> None:
    text = render_qr("tg://login?token=abc123")
    lines = text.splitlines()
    assert len(lines) > 10
    assert len(set(map(len, lines))) == 1
    assert set(text) <= set(" ▀▄█\n")


def test_render_qr_differs_for_different_urls() -> None:
    assert render_qr("tg://login?token=one") != render_qr("tg://login?token=two")


class QrHarness(App[None]):
    def on_mount(self) -> None:
        self.push_screen(QrScreen())


@pytest.mark.asyncio
async def test_qr_screen_layout(monkeypatch) -> None:
    # Без сети: не запрашиваем QR у Telegram, только проверяем вёрстку.
    monkeypatch.setattr(QrScreen, "start", lambda self: None)

    app = QrHarness()
    async with app.run_test(size=(100, 45)) as pilot:
        await pilot.pause(0.3)
        screen = app.screen
        assert screen.query_one("#qr-code", Static) is not None
        assert screen.query_one("#qr-password", Input).disabled
        assert screen.query_one("#qr-use-code", Button) is not None
