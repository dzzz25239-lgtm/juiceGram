"""Главный экран: список чатов слева, переписка справа."""

from __future__ import annotations

import asyncio

from rich.markup import escape
from textual import on, work
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.message import Message
from textual.screen import Screen
from textual.widgets import Button, Footer, Header, Input, Label, ListItem, ListView, Static

from ..telegram import ChatInfo, MessageInfo, describe_error
from .messages import MessageView, shorten


class IncomingMessage(Message):
    """Событие «пришло новое сообщение» из фонового обработчика Telegram."""

    def __init__(self, info: MessageInfo) -> None:
        super().__init__()
        self.info = info


class ReadUpdate(Message):
    """Собеседник прочитал наши сообщения."""

    def __init__(self, chat_id: int, max_id: int) -> None:
        super().__init__()
        self.chat_id = chat_id
        self.max_id = max_id


class StatusUpdate(Message):
    """У собеседника изменился статус «в сети / был(а)»."""

    def __init__(self, chat_id: int) -> None:
        super().__init__()
        self.chat_id = chat_id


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
        self.current_title = ""
        self.reply_to: MessageInfo | None = None

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with Horizontal(id="main-body"):
            yield ListView(id="chats")
            with Vertical(id="dialog-pane"):
                yield MessageView()
                with Vertical(id="compose-area"):
                    with Horizontal(id="reply-bar"):
                        yield Static("", id="reply-text")
                        yield Button("Отмена", id="reply-cancel")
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
            service.listen_reads(self._on_read_update)
            service.listen_statuses(self._on_status_update)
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
        # Загрузка идёт в фоне: даже если Telegram отвечает медленно,
        # интерфейс продолжает реагировать на клики и клавиши.
        self.run_worker(self.open_chat(chat), group="open-chat", exclusive=True)

    async def open_chat(self, chat: ChatInfo) -> None:
        self.current_chat = chat.id
        self.current_title = chat.title
        self.cancel_reply()
        view = self.query_one(MessageView)
        view.border_title = escape(chat.title)
        await self._update_status()
        if self.current_chat != chat.id:
            return
        await self.reload_messages()
        if self.current_chat != chat.id:
            return
        self.query_one("#compose", Input).focus()

    async def _update_status(self) -> None:
        if self.current_chat is None:
            return
        try:
            status = await self.app.service.get_status(self.current_chat)
        except Exception:  # noqa: BLE001 - статус не критичен
            status = ""
        if self.current_chat is None:
            return
        title = escape(self.current_title)
        if status:
            title = f"{title} [dim]· {escape(status)}[/dim]"
        self.query_one(MessageView).border_title = title

    async def reload_messages(self) -> None:
        chat_id = self.current_chat
        if chat_id is None:
            return
        service = self.app.service
        try:
            messages = await service.get_messages(chat_id)
        except Exception as exc:  # noqa: BLE001
            self.notify(describe_error(exc), severity="error", timeout=8)
            return
        if self.current_chat != chat_id:
            return
        await self.query_one(MessageView).show(messages)

    # -------------------------------------------------------------- отправка

    @on(Input.Submitted, "#compose")
    def send_message(self, event: Input.Submitted) -> None:
        text = event.value.strip()
        if not text or self.current_chat is None:
            return
        compose = self.query_one("#compose", Input)
        compose.value = ""
        reply_to = self.reply_to.id if self.reply_to is not None else None
        self.run_worker(
            self._send(self.current_chat, text, reply_to), group="send"
        )

    async def _send(self, chat_id: int, text: str, reply_to: int | None) -> None:
        try:
            await self.app.service.send_message(chat_id, text, reply_to=reply_to)
        except Exception as exc:  # noqa: BLE001
            compose = self.query_one("#compose", Input)
            if not compose.value.strip():
                compose.value = text
            self.notify(describe_error(exc), severity="error", timeout=8)
            return
        if self.reply_to is not None and self.reply_to.id == reply_to:
            self.cancel_reply()
        if self.current_chat == chat_id:
            await self.reload_messages()
            self.query_one("#compose", Input).focus()

    # --------------------------------------------------------------- ответы

    @on(MessageView.Replied)
    async def start_reply(self, event: MessageView.Replied) -> None:
        self.reply_to = event.message
        who = event.message.sender or "сообщение"
        preview = shorten(event.message.text, 40)
        self.query_one("#reply-text", Static).update(
            f"[dim]Ответ на {escape(who)}:[/dim] {escape(preview)}"
        )
        self.query_one("#reply-bar", Horizontal).display = True
        self.query_one("#compose", Input).focus()

    @on(Button.Pressed, "#reply-cancel")
    async def cancel_reply_button(self, event: Button.Pressed) -> None:
        self.cancel_reply()

    def cancel_reply(self) -> None:
        self.reply_to = None
        self.query_one("#reply-bar", Horizontal).display = False

    # ---------------------------------------------------------- inline-кнопки

    @on(Button.Pressed)
    def button_pressed(self, event: Button.Pressed) -> None:
        button_id = event.button.id or ""
        if not button_id.startswith("cb_") or self.current_chat is None:
            return
        try:
            _, message_id, row, col = button_id.split("_")
        except ValueError:
            return
        self.run_worker(
            self._click_button(
                self.current_chat, int(message_id), int(row), int(col)
            ),
            group="buttons",
        )

    async def _click_button(
        self, chat_id: int, message_id: int, row: int, col: int
    ) -> None:
        self.notify("Нажимаю кнопку…", timeout=2)
        try:
            await self.app.service.click_button(chat_id, message_id, row, col)
            # Даём боту немного времени обновить сообщение.
            await asyncio.sleep(0.7)
            if self.current_chat == chat_id:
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
            self.run_worker(
                self._update_status(), group="status", exclusive=True
            )
        else:
            self.notify(f"Новое сообщение от {info.sender or '…'}", timeout=4)

    async def _on_read_update(self, chat_id: int, max_id: int) -> None:
        self.post_message(ReadUpdate(chat_id, max_id))

    async def on_read_update(self, message: ReadUpdate) -> None:
        if self.current_chat is not None and abs(message.chat_id) == abs(self.current_chat):
            self.query_one(MessageView).mark_read(message.max_id)
            self.run_worker(
                self._update_status(), group="status", exclusive=True
            )

    async def _on_status_update(self, chat_id: int) -> None:
        self.post_message(StatusUpdate(chat_id))

    async def on_status_update(self, message: StatusUpdate) -> None:
        if self.current_chat is not None and abs(message.chat_id) == abs(self.current_chat):
            self.run_worker(
                self._update_status(), group="status", exclusive=True
            )

    # ---------------------------------------------------------------- команды

    def action_reload_chats(self) -> None:
        self.run_worker(self._reload_chats_safe())

    async def _reload_chats_safe(self) -> None:
        try:
            await self.reload_chats()
        except Exception as exc:  # noqa: BLE001
            self.notify(describe_error(exc), severity="error", timeout=8)

    def action_focus_chats(self) -> None:
        if self.reply_to is not None:
            self.cancel_reply()
            return
        self.query_one("#chats", ListView).focus()
