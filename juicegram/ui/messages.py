"""Отображение сообщений и inline-кнопок ботов."""

from __future__ import annotations

from rich.markup import escape
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import Button, Static

from ..telegram import MessageInfo


def shorten(text: str, limit: int = 30) -> str:
    flat = " ".join((text or "").split())
    if len(flat) <= limit:
        return flat
    return flat[: limit - 1] + "…"


class MessageView(VerticalScroll):
    """Прокручиваемый список сообщений текущего чата."""

    def __init__(self, **kwargs: object) -> None:
        super().__init__(id="messages", **kwargs)

    async def show(self, messages: list[MessageInfo]) -> None:
        await self.remove_children()
        blocks: list[Vertical] = []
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

    def _block(self, message: MessageInfo) -> Vertical:
        header = f"[dim]{message.time}[/dim]"
        if message.sender:
            header = f"[dim]{message.time} · {escape(message.sender)}[/dim]"
        css_class = "msg out" if message.out else "msg"
        children: list[Static | Horizontal] = [
            Static(f"{header}\n{escape(message.text)}", classes=css_class)
        ]
        for row_index, row in enumerate(message.buttons):
            buttons = [
                Button(
                    shorten(label),
                    id=f"cb_{message.id}_{row_index}_{col_index}",
                    classes="inline-btn",
                )
                for col_index, label in enumerate(row)
            ]
            children.append(Horizontal(*buttons, classes="kb"))
        return Vertical(*children, classes="block")
