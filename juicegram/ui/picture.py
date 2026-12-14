"""Показ картинок в терминале: маленькое превью и окно увеличения.

Картинка рисуется символами «▀»: верхняя половина клетки — один пиксель,
нижняя — другой. Так получается цветной блок нужного размера без
графических библиотек терминала — работает в любом обычном терминале.
"""

from __future__ import annotations

import asyncio
import math
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageOps
from rich.style import Style
from rich.text import Text
from textual import events
from textual.geometry import Size
from textual.message import Message
from textual.scroll_view import ScrollView
from textual.strip import Strip
from textual.widgets import Static

from ..logs import log
from ..media import media_label
from ..telegram import MessageInfo

# На каком фоне показывать прозрачные картинки (примерно цвет панели).
BACKGROUND = (30, 30, 30, 255)


class MediaOpened(Message):
    """Клик по картинке: нужно открыть её в большом окне."""

    def __init__(self, message: MessageInfo) -> None:
        super().__init__()
        self.message = message


def _hex(rgb: tuple[int, int, int]) -> str:
    return f"#{rgb[0]:02x}{rgb[1]:02x}{rgb[2]:02x}"


def _prepare_image(path: Path, max_width: int, max_height: int) -> Image.Image:
    """Открывает картинку и уменьшает её до нужного числа знакомест."""
    max_width = max(1, max_width)
    max_height = max(1, max_height)
    with Image.open(path) as opened:
        # Для больших JPEG просим сразу уменьшить картинку при чтении:
        # так на слабом ноутбуке не тратится лишняя память.
        try:
            opened.draft("RGB", (max_width * 2, max_height * 4))
        except (AttributeError, ValueError):
            pass
        opened.load()
        image = ImageOps.exif_transpose(opened).convert("RGBA")

    width, height = image.size
    if width <= 0 or height <= 0:
        return image
    scale = min(max_width / width, (max_height * 2) / height)
    target_width = max(1, min(max_width, round(width * scale)))
    rows = max(1, min(max_height, math.ceil(height * scale / 2)))
    target_height = rows * 2

    resized = image.resize((target_width, target_height), Image.Resampling.BILINEAR)
    canvas = Image.new("RGBA", resized.size, BACKGROUND)
    canvas.alpha_composite(resized)
    return canvas.convert("RGB")


@lru_cache(maxsize=96)
def _render_cached(
    path: str, mtime_ns: int, max_width: int, max_height: int
) -> tuple[Text, ...]:
    image = _prepare_image(Path(path), max_width, max_height)
    width, height = image.size
    pixels = list(image.getdata())
    lines: list[Text] = []
    for row in range(0, height, 2):
        line = Text()
        top = row * width
        bottom = (row + 1) * width
        run_style: Style | None = None
        run = 0
        for x in range(width):
            top_color = _hex(pixels[top + x])  # type: ignore[arg-type]
            bottom_color = _hex(pixels[bottom + x])  # type: ignore[arg-type]
            style = Style(color=top_color, bgcolor=bottom_color)
            if style != run_style:
                if run:
                    line.append("▀" * run, style=run_style)
                run_style = style
                run = 0
            run += 1
        if run:
            line.append("▀" * run, style=run_style)
        lines.append(line)
    return tuple(lines)


def render_image_blocks(
    path: Path, max_width: int, max_height: int
) -> tuple[Text, ...]:
    """Возвращает строки с цветными блоками для картинки (кэшируется)."""
    stat = path.stat()
    return _render_cached(str(path), stat.st_mtime_ns, max_width, max_height)


def picture_text(
    lines: tuple[Text, ...], footer: str = ""
) -> Text:
    """Собирает строки картинки в один текст с подписью снизу."""
    result = Text()
    for index, line in enumerate(lines):
        if index:
            result.append("\n")
        result.append_text(line)
    if footer:
        result.append("\n")
        result.append(footer, style="dim")
    return result


class PicturePreview(Static, can_focus=True):
    """Маленькая картинка в переписке. Клик или Enter открывает её целиком."""

    BINDINGS = [
        ("enter", "open", "Открыть"),
        ("space", "open", "Открыть"),
    ]

    def __init__(self, message: MessageInfo, **kwargs: object) -> None:
        super().__init__(
            Text(self._label(message), style="dim"),
            classes="picture",
            markup=False,
            **kwargs,
        )
        self.message = message
        self._path: Path | None = None
        self._width = 0
        self._loading = False

    @staticmethod
    def _label(message: MessageInfo) -> str:
        return f"{media_label(message.media_kind, message.media_name, message.media_size)} · …"

    def on_mount(self) -> None:
        self._start_load()

    def _start_load(self) -> None:
        if self._loading:
            return
        service = getattr(self.app, "service", None)
        if service is None or not hasattr(service, "download_media"):
            self.update(Text(media_label(self.message.media_kind), style="dim"))
            return
        self._loading = True
        self.run_worker(
            self._load(service),
            group=f"preview-{self.message.id}",
            exclusive=True,
        )

    async def _load(self, service: object) -> None:
        try:
            path = await service.download_media(  # type: ignore[attr-defined]
                self.message.chat_id, self.message.id
            )
        except Exception as exc:  # noqa: BLE001 - картинка не должна ронять чат
            log.warning(
                "превью сообщения %s: ошибка %s",
                self.message.id,
                type(exc).__name__,
            )
            self.update(Text(f"{media_label(self.message.media_kind)} (не удалось)", style="dim"))
            return
        if path is None:
            self.update(Text(media_label(self.message.media_kind), style="dim"))
            return
        self._path = path
        await self._redraw()

    async def _redraw(self) -> None:
        path = self._path
        if path is None:
            return
        width = self._preview_width()
        try:
            lines = await asyncio.to_thread(render_image_blocks, path, width, 10)
        except Exception as exc:  # noqa: BLE001 - битая картинка не критична
            log.warning(
                "не удалось показать картинку %s: %s",
                self.message.id,
                type(exc).__name__,
            )
            self.update(Text("Не удалось показать картинку", style="dim"))
            return
        self._width = width
        label = media_label(
            self.message.media_kind, self.message.media_name, self.message.media_size
        )
        if width >= 30:
            footer = f"{label} · клик — увеличить"
        else:
            footer = label
        self.update(picture_text(lines, footer=footer))

    def _preview_width(self) -> int:
        try:
            total = self.app.size.width
        except Exception:  # noqa: BLE001 - до раскладки размера ещё нет
            total = 100
        # Слева список чатов, справа рамка и отступы: оставляем им место.
        limit = max(16, min(44, total - 40))
        # Ширину самого виджета берём, когда раскладка уже случилась:
        # иначе картинка окажется шире места и некрасиво перенесётся.
        own = self.size.width
        if own > 0:
            return max(12, min(limit, own))
        return limit

    def on_resize(self, event: events.Resize) -> None:
        if self._path is not None and self._preview_width() != self._width:
            self.run_worker(
                self._redraw,
                group=f"preview-{self.message.id}",
                exclusive=True,
            )

    def action_open(self) -> None:
        self.post_message(MediaOpened(self.message))

    def on_click(self, event: events.Click) -> None:
        if event.button != 1:
            return
        # На двойной клик не открываем второе окно: первого достаточно.
        if event.chain == 1:
            self.post_message(MediaOpened(self.message))
        event.stop()


class PictureView(ScrollView, can_focus=True):
    """Холст окна увеличения: сам прокручивается по двум осям."""

    def __init__(self, **kwargs: object) -> None:
        super().__init__(**kwargs)
        self._strips: list[Strip] = []

    def set_lines(self, lines: tuple[Text, ...]) -> None:
        console = self.app.console
        self._strips = [Strip(list(line.render(console))) for line in lines]
        width = max((strip.cell_length for strip in self._strips), default=0)
        self.virtual_size = Size(width, len(self._strips))
        self.refresh(layout=True)

    def render_line(self, y: int) -> Strip:
        scroll_x, scroll_y = self.scroll_offset
        width = self.scrollable_content_region.width or self.size.width
        index = scroll_y + y
        if index < 0 or index >= len(self._strips):
            return Strip.blank(width)
        strip = self._strips[index]
        return strip.crop(scroll_x, scroll_x + width).adjust_cell_length(width)
