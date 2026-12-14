"""Проверка экранов интерфейса без сети: Textual запускается в «пустом» режиме."""

from __future__ import annotations

import pytest
from textual import events
from textual.app import App, ComposeResult
from textual.containers import Horizontal
from textual.widgets import Button, Input, ListView, Static

from juicegram.app import JuiceGramApp
from juicegram.config import load_config
from juicegram.telegram import MessageInfo
from juicegram.ui.messages import MessageBlock, MessageView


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


@pytest.mark.asyncio
async def test_message_view_marks_read() -> None:
    app = MessagesApp()
    async with app.run_test(size=(100, 30)) as pilot:
        view = app.query_one(MessageView)
        await view.show(
            [
                MessageInfo(
                    id=3,
                    chat_id=1,
                    sender="Вы",
                    text="Привет",
                    time="10:00",
                    out=True,
                    read=False,
                )
            ]
        )
        await pilot.pause()
        text = view.query_one(Static)
        assert "доставлено" in str(text.render())

        view.mark_read(3)
        await pilot.pause()
        assert "прочитано" in str(text.render())


def _double_click(widget) -> events.Click:
    return events.Click(
        widget,
        0,
        0,
        0,
        0,
        1,
        False,
        False,
        False,
        chain=2,
    )


@pytest.mark.asyncio
async def test_double_click_starts_reply() -> None:
    from textual import on

    class Harness(App[None]):
        def __init__(self) -> None:
            super().__init__()
            self.replied: list[MessageInfo] = []

        def compose(self) -> ComposeResult:
            yield MessageView()

        @on(MessageView.Replied)
        def collect(self, event: MessageView.Replied) -> None:
            self.replied.append(event.message)

    app = Harness()
    async with app.run_test(size=(100, 30)) as pilot:
        view = app.query_one(MessageView)
        await view.show(
            [
                MessageInfo(
                    id=5,
                    chat_id=1,
                    sender="Аня",
                    text="Как дела?",
                    time="10:00",
                )
            ]
        )
        await pilot.pause()

        block = view.query_one(MessageBlock)
        view.on_click(_double_click(block))
        await pilot.pause()
        assert [message.id for message in app.replied] == [5]


@pytest.mark.asyncio
async def test_reply_bar_shows_and_cancels(monkeypatch) -> None:
    from juicegram.ui.main import MainScreen

    monkeypatch.setattr(MainScreen, "init", lambda self: None)

    app = MainHarness()
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause(0.3)
        screen = app.screen
        info = MessageInfo(
            id=9,
            chat_id=1,
            sender="Аня",
            text="Как дела?",
            time="10:00",
        )

        await screen.start_reply(MessageView.Replied(info))
        assert screen.reply_to is info
        assert screen.query_one("#reply-bar", Horizontal).display

        screen.cancel_reply()
        assert screen.reply_to is None
        assert not screen.query_one("#reply-bar", Horizontal).display


@pytest.mark.asyncio
async def test_chat_selection_does_not_block_ui(monkeypatch) -> None:
    import asyncio
    import time

    from textual.widgets import ListItem

    from juicegram.telegram import ChatInfo
    from juicegram.ui.main import MainScreen

    monkeypatch.setattr(MainScreen, "init", lambda self: None)
    started: list[int] = []

    async def slow_open(self, chat: ChatInfo) -> None:
        started.append(chat.id)
        await asyncio.sleep(5)

    monkeypatch.setattr(MainScreen, "open_chat", slow_open)

    app = MainHarness()
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause(0.3)
        screen = app.screen
        screen.chats = [ChatInfo(id=1, title="A")]
        list_view = screen.query_one("#chats", ListView)
        event = ListView.Selected(list_view, ListItem(id="chat_0"), 0)

        started_at = time.monotonic()
        await screen.chat_selected(event)
        elapsed = time.monotonic() - started_at
        assert elapsed < 0.5

        await pilot.pause()
        assert started == [1]


@pytest.mark.asyncio
async def test_telegram_events_do_not_crash_screen(monkeypatch) -> None:
    """События Telegram не должны ронять экран.

    Раньше методы-передатчики назывались `_on_read_update` и `_on_status_update`.
    Textual считал их своими обработчиками, вызывал с объектом сообщения и падал
    с TypeError — интерфейс после этого переставал работать.
    """
    from juicegram.ui.main import IncomingMessage, MainScreen, ReadUpdate, StatusUpdate

    monkeypatch.setattr(MainScreen, "init", lambda self: None)

    app = MainHarness()
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause(0.3)
        screen = app.screen
        screen.current_chat = 1
        view = screen.query_one(MessageView)
        await view.show(
            [
                MessageInfo(
                    id=1,
                    chat_id=1,
                    sender="Вы",
                    text="Привет",
                    time="10:00",
                    out=True,
                    read=False,
                )
            ]
        )
        await pilot.pause()

        screen.post_message(IncomingMessage(
            MessageInfo(id=2, chat_id=1, sender="Аня", text="Ответ", time="10:01")
        ))
        screen.post_message(ReadUpdate(1, 1))
        screen.post_message(StatusUpdate(1))
        await pilot.pause(0.3)

        assert app.return_code is None
        assert "прочитано" in str(view.query_one(Static).render())
