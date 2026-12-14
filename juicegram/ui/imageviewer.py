"""Большое окно просмотра картинки с увеличением и прокруткой."""

from __future__ import annotations

import asyncio
from pathlib import Path

from rich.markup import escape
from textual import on, work
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, Label

from ..logs import log
from ..media import format_size, media_label
from ..telegram import MessageInfo
from .picture import PictureView, render_image_blocks

ZOOM_MIN = 0.5
ZOOM_MAX = 3.0
ZOOM_STEP = 0.5
# Больше этого размера исходник для увеличения не качаем: хватит превью.
FULL_IMAGE_LIMIT = 40 * 1024 * 1024


class ImageViewer(ModalScreen[None]):
    """Показывает картинку крупно; +/− меняют масштаб, Esc закрывает."""

    BINDINGS = [
        ("escape", "close", "Закрыть"),
        ("q", "close", "Закрыть"),
        ("plus", "zoom_in", "Увеличить"),
        ("equals_sign", "zoom_in", "Увеличить"),
        ("minus", "zoom_out", "Уменьшить"),
        ("0", "zoom_fit", "Вписать"),
        ("f", "zoom_fit", "Вписать"),
    ]

    def __init__(self, message: MessageInfo) -> None:
        super().__init__()
        self.message = message
        self.zoom = 1.0
        self._path: str | None = None

    def compose(self) -> ComposeResult:
        with Vertical(id="viewer"):
            with Horizontal(id="viewer-head"):
                yield Label(self._title(), id="viewer-title")
                yield Button("✕ Закрыть", id="viewer-close")
            yield Label("Загружаю картинку…", id="viewer-status")
            yield PictureView(id="viewer-picture")

    def _title(self) -> str:
        label = media_label(
            self.message.media_kind, self.message.media_name, self.message.media_size
        )
        return f"[b]{escape(label)}[/b]"

    @work(exclusive=True)
    async def on_mount(self) -> None:
        self.query_one(PictureView).focus()
        service = getattr(self.app, "service", None)
        if service is None or not hasattr(service, "download_media"):
            self._status("Картинка недоступна")
            return
        try:
            preview = await service.download_media(  # type: ignore[attr-defined]
                self.message.chat_id, self.message.id
            )
        except Exception as exc:  # noqa: BLE001 - окно не должно ронять приложение
            log.warning(
                "просмотр картинки %s: ошибка %s",
                self.message.id,
                type(exc).__name__,
            )
            self._status("Не удалось загрузить картинку")
            return
        if preview is None:
            self._status("Не удалось загрузить картинку")
            return
        self._path = str(preview)
        self._draw()
        await self._load_full(service)

    async def _load_full(self, service: object) -> None:
        if not self._can_load_full():
            return
        self._status("Улучшаю качество…")
        try:
            full = await service.download_media(  # type: ignore[attr-defined]
                self.message.chat_id, self.message.id, full=True
            )
        except Exception as exc:  # noqa: BLE001 - превью уже показано
            log.warning(
                "полная картинка %s: ошибка %s",
                self.message.id,
                type(exc).__name__,
            )
            self._draw()
            return
        if full is not None:
            self._path = str(full)
            self._draw()

    def _can_load_full(self) -> bool:
        if self.message.media_kind == "photo":
            return True
        if self.message.media_kind not in {"file", "sticker"}:
            return False
        if not self.message.media_mime.startswith("image/"):
            return False
        return self.message.media_size <= FULL_IMAGE_LIMIT

    def _status(self, text: str) -> None:
        self.query_one("#viewer-status", Label).update(text)

    def _draw(self) -> None:
        if self._path is None or not self.is_mounted:
            return
        self.run_worker(self._redraw, group="viewer-draw", exclusive=True)

    async def _redraw(self) -> None:
        path = self._path
        if path is None:
            return
        width = self._target_width()
        rows = self._target_rows()
        try:
            lines = await asyncio.to_thread(
                render_image_blocks, Path(path), width, rows
            )
        except Exception as exc:  # noqa: BLE001 - битый файл не критичен
            log.warning(
                "не удалось нарисовать картинку %s: %s",
                self.message.id,
                type(exc).__name__,
            )
            self._status("Не удалось показать картинку")
            return
        self.query_one(PictureView).set_lines(lines)
        self._update_status()

    def _update_status(self) -> None:
        size = format_size(self.message.media_size)
        parts = [f"Масштаб {self.zoom * 100:.0f}%"]
        if size:
            parts.append(size)
        if self.zoom > 1.0:
            parts.append("стрелки / колёсико — прокрутка")
        parts.append("+ / − масштаб · Esc закрыть")
        self._status(" · ".join(parts))

    def _target_width(self) -> int:
        base = max(20, self.app.size.width - 6)
        return max(20, min(200, round(base * self.zoom)))

    def _target_rows(self) -> int:
        if self.zoom <= 1.0:
            return max(5, self.app.size.height - 7)
        return max(5, min(160, round((self.app.size.height - 7) * self.zoom)))

    def action_zoom_in(self) -> None:
        self.zoom = min(ZOOM_MAX, self.zoom + ZOOM_STEP)
        self._update_status()
        self._draw()

    def action_zoom_out(self) -> None:
        self.zoom = max(ZOOM_MIN, self.zoom - ZOOM_STEP)
        self._update_status()
        self._draw()

    def action_zoom_fit(self) -> None:
        self.zoom = 1.0
        self._update_status()
        self._draw()

    def action_close(self) -> None:
        log.debug("окно картинки закрыто")
        self.dismiss()

    def on_resize(self) -> None:
        if self._path is not None and self.zoom <= 1.0:
            self._draw()

    @on(Button.Pressed, "#viewer-close")
    def close_button(self, event: Button.Pressed) -> None:
        self.action_close()
