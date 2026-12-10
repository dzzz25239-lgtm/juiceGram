"""Главный экран: список чатов слева, переписка справа."""

from __future__ import annotations

import asyncio

from rich.markup import escape
from textual import on, work
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.message import Message
from textual.screen import Screen
from textual.widgets import Button, Footer, Header, Input, Label, ListItem, ListView

from ..telegram import ChatInfo, MessageInfo, describe_error
from .messages import MessageView


class IncomingMessage(Message):
    """Событие «пришло новое сообщение» из фонового обработчика Telegram."""

    def __init__(self, info: MessageInfo) -> None:
        super().__init__()
        self.info = info


class MainScreen(Screen[None]):
    BINDINGS = [
        ("ctrl+r", "reload_chats", "Обновить чаты"),
        ("escape", "focus_chats", "К списку чатов"),
        ("ctrl+q", "app.quit", "Выход"),
    ]

    def __init__(self, **kwargs: object) -> None:
        super().__init__(**kwargs)
        self.chats: list[ChatInfo] = []
        self.current_chat: int | None = None

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with Horizontal(id="main-body"):
            yield ListView(id="chats")
            with Vertical(id="dialog-pane"):
                yield MessageView()
                yield Input(
                    placeholder="Сообщение… Enter — отправить",
                    id="compose",
                )
        yield Footer()

    def on_mount(self) -> None:
        self.init()

    # ------------------------------------------------------------------ старт

    @work(exclusive=True)
    async def init(self) -> None:
        service = self.app.service
        try:
            if not await service.is_authorized():
                self.app.show_login()
                return
            service.listen(self._on_telegram_update)
            await self.reload_chats()
        except Exception as exc:  # noqa: BLE001
            self.notify(describe_error(exc), severity="error", timeout=8)

    async def reload_chats(self) -> None:
        service = self.app.service
        chats = await service.get_chats()
        self.chats = chats

        view = self.query_one("#chats", ListView)
        await view.remove_children()
        if not chats:
            await view.mount(ListItem(Label("Чатов нет", classes="hint")))
            return

        items = [
            ListItem(
                Label(self._chat_label(chat)),
                id=f"chat_{index}",
            )
            for index, chat in enumerate(chats)
        ]
        await view.mount_all(items)
        view.focus()

    def _chat_label(self, chat: ChatInfo) -> str:
        title = escape(chat.title)
        if chat.unread:
            return f"{title} [dim]({chat.unread})[/dim]"
        return title

    @on(ListView.Selected, "#chats")
    async def chat_selected(self, event: ListView.Selected) -> None:
        item_id = event.item.id or ""
        if not item_id.startswith("chat_"):
            return
        try:
            index = int(item_id.removeprefix("chat_"))
            chat = self.chats[index]
        except (ValueError, IndexError):
            return
        await self.open_chat(chat)

    async def open_chat(self, chat: ChatInfo) -> None:
        self.current_chat = chat.id
        view = self.query_one(MessageView)
        view.border_title = escape(chat.title)
        await self.reload_messages()
        self.query_one("#compose", Input).focus()

    async def reload_messages(self) -> None:
        if self.current_chat is None:
            return
        service = self.app.service
        try:
            messages = await service.get_messages(self.current_chat)
        except Exception as exc:  # noqa: BLE001
            self.notify(describe_error(exc), severity="error", timeout=8)
            return
        await self.query_one(MessageView).show(messages)

    # -------------------------------------------------------------- отправка

    @on(Input.Submitted, "#compose")
    async def send_message(self, event: Input.Submitted) -> None:
        text = event.value.strip()
        if not text or self.current_chat is None:
            return
        compose = self.query_one("#compose", Input)
        compose.value = ""
        try:
            await self.app.service.send_message(self.current_chat, text)
        except Exception as exc:  # noqa: BLE001
            compose.value = text
            self.notify(describe_error(exc), severity="error", timeout=8)
            return
        await self.reload_messages()
        compose.focus()

    # ---------------------------------------------------------- inline-кнопки

    @on(Button.Pressed)
    async def button_pressed(self, event: Button.Pressed) -> None:
        button_id = event.button.id or ""
        if not button_id.startswith("cb_") or self.current_chat is None:
            return
        try:
            _, message_id, row, col = button_id.split("_")
        except ValueError:
            return

        self.notify("Нажимаю кнопку…", timeout=2)
        try:
            await self.app.service.click_button(
                self.current_chat, int(message_id), int(row), int(col)
            )
            # Даём боту немного времени обновить сообщение.
            await asyncio.sleep(0.7)
            await self.reload_messages()
        except Exception as exc:  # noqa: BLE001
            self.notify(describe_error(exc), severity="error", timeout=8)

    # ------------------------------------------------------ новые сообщения

    async def _on_telegram_update(self, info: MessageInfo) -> None:
        """Вызывается из обработчика Telethon; безопасно передаём в UI."""
        self.post_message(IncomingMessage(info))

    async def on_incoming_message(self, message: IncomingMessage) -> None:
        info = message.info
        if self.current_chat is not None and abs(info.chat_id) == abs(self.current_chat):
            await self.query_one(MessageView).append(info)
        else:
            self.notify(f"Новое сообщение от {info.sender or '…'}", timeout=4)

    # ---------------------------------------------------------------- команды

    def action_reload_chats(self) -> None:
        self.run_worker(self._reload_chats_safe())

    async def _reload_chats_safe(self) -> None:
        try:
            await self.reload_chats()
        except Exception as exc:  # noqa: BLE001
            self.notify(describe_error(exc), severity="error", timeout=8)

    def action_focus_chats(self) -> None:
        self.query_one("#chats", ListView).focus()
