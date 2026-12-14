"""Окно выбора файла: обычный проводник, только внутри терминала."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path

from rich.markup import escape
from textual import on
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.screen import Screen
from textual.widgets import Button, Footer, Header, Input, Label, ListItem, ListView, Static

from ..logs import log
from ..media import MAX_DIR_ENTRIES, format_size


class FilePickerScreen(Screen[Path | None]):
    """Отдельное окно: ходим по папкам и выбираем файл для отправки."""

    BINDINGS = [("escape", "cancel", "Отмена")]

    def __init__(self, start: Path | None = None) -> None:
        super().__init__()
        self.current = (start or Path.home()).expanduser()
        self.entries: list[Path] = []

    def compose(self) -> ComposeResult:
        yield Header(show_clock=False)
        with Vertical(id="picker"):
            yield Label("Выберите файл", classes="title")
            yield Label("", id="picker-dir", classes="hint")
            with Horizontal(id="picker-path-row"):
                yield Input(
                    placeholder="Путь к папке или файлу…",
                    id="picker-path",
                )
                yield Button("Перейти", id="picker-go")
            yield Static("", id="picker-error", classes="error")
            yield ListView(id="picker-list")
            with Horizontal(classes="buttons"):
                yield Button("Выбрать", id="picker-choose", variant="primary")
                yield Button("Отмена", id="picker-cancel")
        yield Footer()

    def on_mount(self) -> None:
        self.run_worker(self._open(self.current), group="picker", exclusive=True)

    async def _open(self, path: Path) -> None:
        try:
            folder, entries = await asyncio.to_thread(self._collect, path)
        except OSError as exc:
            self._error(f"Не удалось открыть папку: {exc.strerror or exc}")
            return
        self.current = folder
        self.entries = entries
        self.query_one("#picker-dir", Label).update(
            f"[dim]{escape(str(folder))}[/dim]"
        )
        self.query_one("#picker-path", Input).value = str(folder)
        self._error("")
        view = self.query_one("#picker-list", ListView)
        await view.remove_children()
        if not entries:
            await view.mount(ListItem(Label("Здесь пусто", classes="hint")))
            return
        items = [self._item(path, index) for index, path in enumerate(entries)]
        await view.mount_all(items)
        view.index = 0
        view.focus()
        log.debug("файловое окно: показано %d записей", len(entries))

    @staticmethod
    def _collect(path: Path) -> tuple[Path, list[Path]]:
        folder = path.expanduser().resolve()
        if folder.is_file():
            folder = folder.parent
        if not folder.is_dir():
            raise NotADirectoryError(f"Не папка: {folder}")
        found: list[Path] = []
        with os.scandir(folder) as iterator:
            for entry in iterator:
                try:
                    if entry.is_dir(follow_symlinks=False):
                        found.append(Path(entry.path))
                    elif entry.is_file(follow_symlinks=False):
                        found.append(Path(entry.path))
                except OSError:
                    continue
        found.sort(key=lambda item: (not item.is_dir(), item.name.casefold()))
        return folder, found[:MAX_DIR_ENTRIES]

    @staticmethod
    def _item(path: Path, index: int) -> ListItem:
        if path.is_dir():
            markup = f"📁 [bold]{escape(path.name)}/[/bold]"
        else:
            try:
                size = format_size(path.stat().st_size)
            except OSError:
                size = "?"
            markup = f"📄 {escape(path.name)}  [dim]{size}[/dim]"
        return ListItem(Label(markup), id=f"entry_{index}")

    def _error(self, text: str) -> None:
        self.query_one("#picker-error", Static).update(text)

    @on(ListView.Selected, "#picker-list")
    async def entry_selected(self, event: ListView.Selected) -> None:
        item_id = event.item.id or ""
        if not item_id.startswith("entry_"):
            return
        index = event.list_view.index
        if index is None or index >= len(self.entries):
            return
        entry = self.entries[index]
        if entry.is_dir():
            await self._open(entry)
        else:
            self.dismiss(entry)

    @on(Button.Pressed, "#picker-go")
    async def go_clicked(self, event: Button.Pressed) -> None:
        await self._go(self.query_one("#picker-path", Input).value)

    @on(Input.Submitted, "#picker-path")
    async def path_submitted(self, event: Input.Submitted) -> None:
        await self._go(event.value)

    async def _go(self, text: str) -> None:
        value = text.strip()
        if not value:
            return
        path = Path(value).expanduser()
        if not path.is_absolute():
            path = self.current / path
        if path.is_file():
            self.dismiss(path)
        else:
            await self._open(path)

    @on(Button.Pressed, "#picker-choose")
    async def choose_clicked(self, event: Button.Pressed) -> None:
        view = self.query_one("#picker-list", ListView)
        index = view.index
        if index is None or index >= len(self.entries):
            self._error("Сначала выберите файл в списке")
            return
        entry = self.entries[index]
        if entry.is_dir():
            await self._open(entry)
        else:
            self.dismiss(entry)

    @on(Button.Pressed, "#picker-cancel")
    def cancel_clicked(self, event: Button.Pressed) -> None:
        self.action_cancel()

    def action_cancel(self) -> None:
        log.debug("выбор файла отменён")
        self.dismiss(None)
