"""Проверка экранов интерфейса без сети: Textual запускается в «пустом» режиме."""

from __future__ import annotations

import pytest
from textual.widgets import Button, Input, Static

from juicegram.app import JuiceGramApp
from juicegram.config import load_config


@pytest.fixture
def config_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("JUICEGRAM_CONFIG_DIR", str(tmp_path))
    monkeypatch.delenv("TELEGRAM_API_ID", raising=False)
    monkeypatch.delenv("TELEGRAM_API_HASH", raising=False)
    monkeypatch.delenv("TELEGRAM_PHONE", raising=False)
    return tmp_path


async def wait_for_screen(pilot) -> None:
    """Textual переключает экраны с небольшой задержкой — даём ей пройти."""
    await pilot.pause(0.3)


@pytest.mark.asyncio
async def test_setup_screen_is_shown_on_first_run(config_dir) -> None:
    app = JuiceGramApp()
    async with app.run_test(size=(100, 40)) as pilot:
        await wait_for_screen(pilot)
        assert app.query_one("#api_id", Input)
        assert app.query_one("#save", Button)


@pytest.mark.asyncio
async def test_setup_saves_config(config_dir, monkeypatch) -> None:
    monkeypatch.setattr(JuiceGramApp, "show_login", lambda self: None)

    app = JuiceGramApp()
    async with app.run_test(size=(100, 40)) as pilot:
        await wait_for_screen(pilot)
        app.query_one("#api_id", Input).value = "12345"
        app.query_one("#api_hash", Input).value = "0123456789abcdef0123456789abcdef"
        app.query_one("#phone", Input).value = "+7 (999) 123-45-67"
        await pilot.click("#save")
        await pilot.pause()

    saved = load_config()
    assert saved.api_id == 12345
    assert saved.api_hash == "0123456789abcdef0123456789abcdef"
    assert saved.phone == "+79991234567"


@pytest.mark.asyncio
async def test_setup_rejects_bad_api_id(config_dir) -> None:
    app = JuiceGramApp()
    async with app.run_test(size=(100, 40)) as pilot:
        await wait_for_screen(pilot)
        app.query_one("#api_id", Input).value = "не-число"
        await pilot.click("#save")
        await pilot.pause()
        error = app.query_one("#error", Static).render()
        assert "api_id" in str(error)
