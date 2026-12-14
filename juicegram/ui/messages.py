"""Отображение сообщений, ответов и inline-кнопок ботов."""

from __future__ import annotations

from rich.markup import escape
from textual import events
from textual.containers import Horizontal, Vertical, VerticalGroup, VerticalScroll
from textual.message import Message
from textual.widgets import Button, Static

from ..logs import log
from ..media import is_image, media_label
from ..telegram import MessageInfo
from .picture import PicturePreview


def shorten(text: str, limit: int = 30) -> str:
    flat = " ".join((text or "").split())
    if len(flat) <= limit:
        return flat
    return flat[: limit - 1] + "…"


def read_mark(message: MessageInfo) -> str:
    """Короткая отметка о судьбе отправленного сообщения."""
    if not message.out:
        return ""
    if message.read is True:
        return "✓✓ прочитано"
    if message.read is False:
        return "✓ доставлено"
    return "✓ отправлено"


class MessageBlock(Vertical):
    """Одно сообщение целиком: текст, ответ-цитата и кнопки."""

    def __init__(self, message: MessageInfo, *children, **kwargs: object) -> None:
        super().__init__(*children, classes="block", **kwargs)
        self.message = message


class MessageView(VerticalScroll):
    """Прокручиваемый список сообщений текущего чата."""

    class Replied(Message):
        """Двойной клик по сообщению: начать ответ на него."""

        def __init__(self, message: MessageInfo) -> None:
            super().__init__()
            self.message = message

    def __init__(self, **kwargs: object) -> None:
        super().__init__(id="messages", **kwargs)
        self._rendered: dict[int, tuple[MessageInfo, Static]] = {}

    async def show(self, messages: list[MessageInfo]) -> None:
        await self.remove_children()
        self._rendered.clear()
        blocks: list[MessageBlock] = []
        for message in messages:
            blocks.append(self._block(message))
        if not blocks:
            await self.mount(Static("Сообщений пока нет", classes="hint"))
            return
        await self.mount_all(blocks)
        self.scroll_end(animate=False)

    async def append(self, message: MessageInfo) -> None:
        await self.mount(self._block(message))
        self.scroll_end(animate=False)

    def mark_read(self, max_id: int) -> None:
        """Собеседник прочитал наши сообщения до max_id включительно."""
        for message_id, (message, widget) in self._rendered.items():
            if message.out and message.read is False and message_id <= max_id:
                message.read = True
                widget.update(self._render_header(message))

    def on_click(self, event: events.Click) -> None:
        """Двойной клик по сообщению — ответ на него."""
        if event.button != 1 or event.chain != 2:
            return
        widget = event.widget
        while widget is not None:
            if isinstance(widget, Button):
                log.debug("двойной клик по кнопке — это обычное нажатие")
                return
            if isinstance(widget, MessageBlock):
                self.post_message(self.Replied(widget.message))
                event.stop()
                return
            widget = widget.parent

    def _block(self, message: MessageInfo) -> MessageBlock:
        css_class = "msg out" if message.out else "msg"
        header = Static(self._render_header(message), classes="msg-head")
        children: list[Static | PicturePreview] = [header]
        if is_image(message.media_kind, message.media_name, message.media_mime):
            children.append(PicturePreview(message))
        elif message.media_kind:
            children.append(
                Static(
                    escape(
                        media_label(
                            message.media_kind,
                            message.media_name,
                            message.media_size,
                        )
                    ),
                    classes="msg-media",
                )
            )
        if message.text:
            children.append(Static(escape(message.text), classes="msg-text"))
        content = VerticalGroup(*children, classes=css_class)
        rows: list[Horizontal] = []
        for row_index, row in enumerate(message.buttons):
            buttons = [
                Button(
                    shorten(label),
                    id=f"cb_{message.id}_{row_index}_{col_index}",
                    classes="inline-btn",
                )
                for col_index, label in enumerate(row)
            ]
            rows.append(Horizontal(*buttons, classes="kb"))
        self._rendered[message.id] = (message, header)
        return MessageBlock(message, content, *rows)

    def _render_header(self, message: MessageInfo) -> str:
        parts = [self._header(message)]
        if message.reply_to_id is not None:
            preview = message.reply_preview or "сообщение"
            parts.append(f"[dim]↳ {escape(shorten(preview, 60))}[/dim]")
        return "\n".join(parts)

    @staticmethod
    def _header(message: MessageInfo) -> str:
        header = [message.time]
        if message.sender:
            header.append(escape(message.sender))
        mark = read_mark(message)
        if mark:
            header.append(mark)
        return "[dim]" + " · ".join(header) + "[/dim]"
