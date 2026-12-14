"""Проверка превью картинок, отправки файлов и окна выбора без сети."""

from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image
from textual import on
from textual.app import App, ComposeResult
from textual.widgets import ListView

from juicegram.telegram import MessageInfo
from juicegram.ui.filedialog import FilePickerScreen
from juicegram.ui.imageviewer import ImageViewer
from juicegram.ui.main import MainScreen
from juicegram.ui.messages import MessageView
from juicegram.ui.picture import MediaOpened, PicturePreview, PictureView


def make_picture(path: Path) -> Path:
    Image.new("RGB", (120, 60), (20, 140, 220)).save(path)
    return path


class FakeService:
    def __init__(self, image: Path | None = None) -> None:
        self.image = image
        self.downloads: list[tuple[int, int, bool]] = []
        self.files: list[tuple[int, Path, str, int | None]] = []
        self.messages: list[MessageInfo] = []

    async def download_media(
        self, chat_id: int, message_id: int, *, full: bool = False
    ) -> Path | None:
        self.downloads.append((chat_id, message_id, full))
        return self.image

    async def send_file(
        self,
        chat_id: int,
        path: Path,
        caption: str = "",
        reply_to: int | None = None,
        progress=None,
    ) -> None:
        if progress is not None:
            await progress(1, 1)
        self.files.append((chat_id, path, caption, reply_to))

    async def get_messages(self, chat_id: int, limit: int = 50):
        return self.messages

    async def send_message(self, chat_id: int, text: str, reply_to=None) -> None:
        return None


class MessagesApp(App[None]):
    def __init__(self, service: FakeService) -> None:
        super().__init__()
        self.service = service
        self.opened: list[int] = []

    def compose(self) -> ComposeResult:
        yield MessageView()

    @on(MediaOpened)
    def collect(self, event: MediaOpened) -> None:
        self.opened.append(event.message.id)


class MainApp(App[None]):
    CSS_PATH = str(Path(__file__).resolve().parent.parent / "juicegram" / "app.tcss")

    def __init__(self, service: FakeService) -> None:
        super().__init__()
        self.service = service

    def on_mount(self) -> None:
        self.push_screen(MainScreen())


class PickerApp(App[None]):
    def __init__(self, start: Path) -> None:
        super().__init__()
        self.start = start
        self.results: list[Path | None] = []

    def on_mount(self) -> None:
        self.push_screen(FilePickerScreen(self.start), self.results.append)


class ViewerApp(App[None]):
    def __init__(self, service: FakeService, message: MessageInfo) -> None:
        super().__init__()
        self.service = service
        self.message = message

    def on_mount(self) -> None:
        self.push_screen(ImageViewer(self.message))


@pytest.mark.asyncio
async def test_photo_preview_and_open(tmp_path: Path) -> None:
    picture = make_picture(tmp_path / "photo.png")
    service = FakeService(picture)
    info = MessageInfo(
        id=10,
        chat_id=1,
        sender="Аня",
        text="",
        time="10:00",
        media_kind="photo",
        media_mime="image/png",
    )
    app = MessagesApp(service)
    async with app.run_test(size=(120, 40)) as pilot:
        view = app.query_one(MessageView)
        await view.show([info])
        preview: PicturePreview | None = None
        for _ in range(30):
            await pilot.pause(0.05)
            found = app.query(PicturePreview)
            if found and "▀" in found[0].content.plain:
                preview = found[0]
                break
        assert preview is not None
        assert "▀" in preview.content.plain
        assert service.downloads == [(1, 10, False)]

        preview.action_open()
        await pilot.pause(0.2)
        assert app.opened == [10]


@pytest.mark.asyncio
async def test_attachment_shows_and_cancels(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(MainScreen, "init", lambda self: None)
    file = tmp_path / "документ.pdf"
    file.write_bytes(b"%PDF-1.4 test")
    app = MainApp(FakeService())
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause(0.3)
        screen = app.screen
        screen.attach_file(file)
        assert screen.attachment == file
        assert screen.query_one("#attach-bar").display

        screen.action_focus_chats()
        assert screen.attachment is None
        assert not screen.query_one("#attach-bar").display


@pytest.mark.asyncio
async def test_attach_button_opens_picker(monkeypatch) -> None:
    monkeypatch.setattr(MainScreen, "init", lambda self: None)
    app = MainApp(FakeService())
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause(0.3)
        await pilot.click("#attach")
        await pilot.pause(0.4)
        assert isinstance(app.screen, FilePickerScreen)

        await pilot.press("escape")
        await pilot.pause(0.3)
        assert isinstance(app.screen, MainScreen)


@pytest.mark.asyncio
async def test_escape_cancels_attachment(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(MainScreen, "init", lambda self: None)
    file = tmp_path / "файл.txt"
    file.write_text("данные", encoding="utf-8")
    app = MainApp(FakeService())
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause(0.3)
        screen = app.screen
        screen.attach_file(file)
        assert screen.attachment == file

        await pilot.press("escape")
        await pilot.pause(0.2)
        assert screen.attachment is None
        assert not screen.query_one("#attach-bar").display


@pytest.mark.asyncio
async def test_attachment_is_sent_with_caption(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(MainScreen, "init", lambda self: None)
    file = tmp_path / "фото.png"
    make_picture(file)
    service = FakeService(file)
    app = MainApp(service)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause(0.3)
        screen = app.screen
        screen.current_chat = 1
        screen.attach_file(file)

        screen.submit_message("подпись к фото")
        for _ in range(30):
            await pilot.pause(0.05)
            if service.files:
                break

        assert service.files == [(1, file, "подпись к фото", None)]
        assert screen.attachment is None
        assert not screen.query_one("#attach-bar").display


@pytest.mark.asyncio
async def test_path_in_input_is_attached(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(MainScreen, "init", lambda self: None)
    file = tmp_path / "файл.txt"
    file.write_text("привет", encoding="utf-8")
    service = FakeService(file)
    app = MainApp(service)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause(0.3)
        screen = app.screen
        screen.current_chat = 1

        screen.submit_message(str(file))
        await pilot.pause(0.2)

        assert screen.attachment == file
        assert service.files == []


@pytest.mark.asyncio
async def test_file_picker_returns_selected_file(tmp_path: Path) -> None:
    file = tmp_path / "a.txt"
    file.write_text("hello", encoding="utf-8")
    app = PickerApp(tmp_path)
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.pause(0.5)
        screen = app.screen
        assert isinstance(screen, FilePickerScreen)
        assert file in screen.entries

        view = screen.query_one("#picker-list", ListView)
        view.index = screen.entries.index(file)
        await pilot.click("#picker-choose")
        await pilot.pause(0.2)

        assert app.results == [file]


@pytest.mark.asyncio
async def test_main_screen_opens_image_viewer(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(MainScreen, "init", lambda self: None)
    picture = make_picture(tmp_path / "photo.png")
    service = FakeService(picture)
    info = MessageInfo(
        id=12,
        chat_id=1,
        sender="Аня",
        text="",
        time="10:00",
        media_kind="photo",
        media_mime="image/png",
    )
    app = MainApp(service)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause(0.3)
        screen = app.screen
        await screen.query_one(MessageView).show([info])
        preview = None
        for _ in range(30):
            await pilot.pause(0.05)
            found = screen.query(PicturePreview)
            if found:
                preview = found[0]
                break
        assert preview is not None
        preview.action_open()
        await pilot.pause(0.4)
        assert isinstance(app.screen, ImageViewer)


@pytest.mark.asyncio
async def test_image_viewer_zooms(tmp_path: Path) -> None:
    picture = make_picture(tmp_path / "photo.png")
    service = FakeService(picture)
    info = MessageInfo(
        id=11,
        chat_id=1,
        sender="Аня",
        text="",
        time="10:00",
        media_kind="photo",
        media_mime="image/png",
    )
    app = ViewerApp(service, info)
    async with app.run_test(size=(120, 40)) as pilot:
        for _ in range(30):
            await pilot.pause(0.05)
            if app.screen.query(PictureView):
                view = app.screen.query_one(PictureView)
                if view._strips:
                    break
        assert isinstance(app.screen, ImageViewer)
        view = app.screen.query_one(PictureView)
        assert view._strips

        before = app.screen.zoom
        await pilot.press("plus")
        await pilot.pause(0.3)
        assert app.screen.zoom > before
