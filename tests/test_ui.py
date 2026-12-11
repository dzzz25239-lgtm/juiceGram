"""Проверка экранов интерфейса без сети: Textual запускается в «пустом» режиме."""

from __future__ import annotations

import pytest
from textual.app import App, ComposeResult
from textual.widgets import Button, Input, ListView, Static

from juicegram.app import JuiceGramApp
from juicegram.config import load_config
from juicegram.telegram import MessageInfo
from juicegram.ui.messages import MessageView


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
        screen = app.screen
        assert screen.query_one("#api_id", Input)
        assert screen.query_one("#save", Button)


@pytest.mark.asyncio
async def test_app_uses_normal_asyncio_tasks(config_dir) -> None:
    """Eager-задачи Textual ломают Telethon: проверяем, что мы их отключили."""
    import asyncio

    app = JuiceGramApp()
    async with app.run_test(size=(100, 40)) as pilot:
        await pilot.pause(0.2)
        assert asyncio.get_running_loop().get_task_factory() is None


@pytest.mark.asyncio
async def test_setup_saves_config(config_dir, monkeypatch) -> None:
    monkeypatch.setattr(JuiceGramApp, "show_qr", lambda self: None)

    app = JuiceGramApp()
    async with app.run_test(size=(100, 40)) as pilot:
        await wait_for_screen(pilot)
        screen = app.screen
        screen.query_one("#api_id", Input).value = "12345"
        screen.query_one("#api_hash", Input).value = "0123456789abcdef0123456789abcdef"
        screen.query_one("#phone", Input).value = "+7 (999) 123-45-67"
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
        screen = app.screen
        screen.query_one("#api_id", Input).value = "не-число"
        await pilot.click("#save")
        await pilot.pause()
        error = screen.query_one("#error", Static).render()
        assert "api_id" in str(error)


class MessagesApp(App[None]):
    def compose(self) -> ComposeResult:
        yield MessageView()


class MainHarness(App[None]):
    def on_mount(self) -> None:
        from juicegram.ui.main import MainScreen

        self.push_screen(MainScreen())


@pytest.mark.asyncio
async def test_main_screen_layout(monkeypatch) -> None:
    from juicegram.ui.main import MainScreen

    # Без сети: не подключаемся к Telegram, только проверяем вёрстку.
    monkeypatch.setattr(MainScreen, "init", lambda self: None)

    app = MainHarness()
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause(0.3)
        screen = app.screen
        assert screen.query_one("#chats", ListView) is not None
        assert screen.query_one(MessageView) is not None
        assert screen.query_one("#compose", Input) is not None


@pytest.mark.asyncio
async def test_message_view_shows_inline_buttons() -> None:
    app = MessagesApp()
    async with app.run_test(size=(100, 30)) as pilot:
        view = app.query_one(MessageView)
        await view.show(
            [
                MessageInfo(
                    id=7,
                    chat_id=1,
                    sender="Бот",
                    text="Выберите вариант",
                    time="10:00",
                    buttons=[["Да", "Нет"]],
                )
            ]
        )
        await pilot.pause()
        buttons = app.screen.query(Button)
        assert [button.id for button in buttons] == ["cb_7_0_0", "cb_7_0_1"]
