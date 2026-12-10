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


@pytest.mark.asyncio
async def test_qr_screen_with_app_styles(tmp_path, monkeypatch) -> None:
    """Экран QR должен нормально собираться с настоящим оформлением juiceGram."""
    from juicegram.app import JuiceGramApp
    from juicegram.config import Config, save_config
    from juicegram.ui.login import LoginScreen

    monkeypatch.setenv("JUICEGRAM_CONFIG_DIR", str(tmp_path))
    monkeypatch.setattr(LoginScreen, "resume_session", lambda self: None)
    monkeypatch.setattr(QrScreen, "start", lambda self: None)
    save_config(Config(api_id=12345, api_hash="0" * 32, phone="+79990000000"))

    app = JuiceGramApp()
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause(0.3)
        app.show_qr()
        await pilot.pause(0.3)
        screen = app.screen
        assert isinstance(screen, QrScreen)
        assert screen.query_one("#qr-code", Static) is not None
        assert screen.query_one("#qr-side") is not None
