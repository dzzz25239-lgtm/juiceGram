"""Главный экран: список чатов слева, переписка справа."""

from __future__ import annotations

import asyncio
import time
from pathlib import Path
from urllib.parse import unquote, urlparse

from rich.markup import escape
from textual import events, on, work
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.message import Message
from textual.screen import Screen
from textual.widgets import Button, Footer, Header, Input, Label, ListItem, ListView, Static

from ..logs import log
from ..media import format_size
from ..telegram import ChatInfo, MessageInfo, describe_error
from .filedialog import FilePickerScreen
from .imageviewer import ImageViewer
from .messages import MessageView, shorten
from .picture import MediaOpened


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
        ("ctrl+o", "attach_file", "Прикрепить файл"),
        ("escape", "focus_chats", "К списку чатов"),
        ("ctrl+q", "app.quit", "Выход"),
    ]

    def __init__(self, **kwargs: object) -> None:
        super().__init__(**kwargs)
        self.chats: list[ChatInfo] = []
        self.current_chat: int | None = None
        self.current_title = ""
        self.reply_to: MessageInfo | None = None
        self.attachment: Path | None = None
        # Показ сообщений и список чатов не должны обновляться одновременно:
        # иначе два обновления могут перемешать виджеты и «подвесить» экран.
        self._messages_lock = asyncio.Lock()
        self._chats_lock = asyncio.Lock()

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with Horizontal(id="main-body"):
            yield ListView(id="chats")
            with Vertical(id="dialog-pane"):
                yield MessageView()
                with Vertical(id="compose-area"):
                    with Horizontal(id="attach-bar"):
                        yield Static("", id="attach-text")
                        yield Button("✕", id="attach-cancel")
                    with Horizontal(id="reply-bar"):
                        yield Static("", id="reply-text")
                        yield Button("Отмена", id="reply-cancel")
                    with Horizontal(id="compose-row"):
                        yield Input(
                            placeholder="Сообщение… Enter — отправить",
                            id="compose",
                        )
                        yield Button("📎", id="attach", classes="compose-btn")
                        yield Button("➤", id="send", classes="compose-btn")
        yield Footer()

    def on_mount(self) -> None:
        self.init()

    # ------------------------------------------------------------------ старт

    @work(exclusive=True)
    async def init(self) -> None:
        log.info("загрузка чатов: начало")
        service = self.app.service
        try:
            if not await service.is_authorized():
                log.info("аккаунт не авторизован, показываю вход")
                self.app.show_login()
                return
            service.listen(self.push_telegram_message)
            service.listen_reads(self.push_read_update)
            service.listen_statuses(self.push_status_update)
            log.info("подписки на события Telegram включены")
            await self.reload_chats()
        except Exception as exc:  # noqa: BLE001
            log.exception("не удалось загрузить чаты")
            self.notify(describe_error(exc), severity="error", timeout=8)

    async def reload_chats(self) -> None:
        async with self._chats_lock:
            started = time.monotonic()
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
            log.debug(
                "список чатов обновлён: %d за %.0f мс",
                len(chats),
                (time.monotonic() - started) * 1000,
            )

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
        log.info("выбран чат %s (id=%s)", index, chat.id)
        # Загрузка идёт в фоне: даже если Telegram отвечает медленно,
        # интерфейс продолжает реагировать на клики и клавиши.
        self.run_worker(
            self._open_chat_safe(chat), group="open-chat", exclusive=True
        )

    async def _open_chat_safe(self, chat: ChatInfo) -> None:
        """Открывает чат, не давая ошибке закрыть всё приложение."""
        try:
            await self.open_chat(chat)
        except Exception as exc:  # noqa: BLE001
            log.exception("не удалось открыть чат %s", chat.id)
            self.notify(describe_error(exc), severity="error", timeout=8)

    async def open_chat(self, chat: ChatInfo) -> None:
        started = time.monotonic()
        log.info("открываю чат %s", chat.id)
        self.current_chat = chat.id
        self.current_title = chat.title
        self.cancel_reply()
        self.cancel_attachment()
        view = self.query_one(MessageView)
        view.border_title = escape(chat.title)
        await self._update_status()
        if self.current_chat != chat.id:
            log.debug("чат %s сменился, пока грузился статус", chat.id)
            return
        await self.reload_messages()
        if self.current_chat != chat.id:
            log.debug("чат %s сменился, пока грузились сообщения", chat.id)
            return
        self.query_one("#compose", Input).focus()
        log.debug("чат %s открыт за %.0f мс", chat.id, (time.monotonic() - started) * 1000)

    async def _update_status(self) -> None:
        if self.current_chat is None:
            return
        try:
            status = await self.app.service.get_status(self.current_chat)
        except Exception as exc:  # noqa: BLE001 - статус не критичен
            log.warning("статус: ошибка %s", type(exc).__name__)
            status = ""
        if self.current_chat is None:
            return
        title = escape(self.current_title)
        if status:
            title = f"{title} [dim]· {escape(status)}[/dim]"
        self.query_one(MessageView).border_title = title

    @work(exclusive=True, group="status")
    async def refresh_status(self) -> None:
        """Обновляет строку «был(а) в …» в заголовке чата."""
        try:
            await self._update_status()
        except Exception:  # noqa: BLE001 - статус не должен ронять экран
            log.exception("не удалось обновить статус собеседника")

    async def reload_messages(self) -> None:
        chat_id = self.current_chat
        if chat_id is None:
            return
        async with self._messages_lock:
            started = time.monotonic()
            service = self.app.service
            try:
                messages = await service.get_messages(chat_id)
            except Exception as exc:  # noqa: BLE001
                log.warning(
                    "сообщения чата %s: ошибка %s", chat_id, type(exc).__name__
                )
                self.notify(describe_error(exc), severity="error", timeout=8)
                return
            if self.current_chat != chat_id:
                log.debug("сообщения чата %s устарели, не показываю", chat_id)
                return
            await self.query_one(MessageView).show(messages)
            log.debug(
                "сообщения чата %s показаны: %d за %.0f мс",
                chat_id,
                len(messages),
                (time.monotonic() - started) * 1000,
            )

    # -------------------------------------------------------------- отправка

    @on(Input.Submitted, "#compose")
    def send_message(self, event: Input.Submitted) -> None:
        self.submit_message(event.value)

    @on(Button.Pressed, "#send")
    def send_button(self, event: Button.Pressed) -> None:
        self.submit_message(self.query_one("#compose", Input).value)

    def submit_message(self, raw: str) -> None:
        chat_id = self.current_chat
        if chat_id is None:
            return
        text = raw.strip()
        # Если в поле вставили или перетащили путь к файлу — прикрепляем его.
        if self.attachment is None and text:
            candidate = self.path_from_text(text)
            if candidate is not None:
                if candidate.is_file():
                    self.query_one("#compose", Input).value = ""
                    self.attach_file(candidate)
                    return
                if candidate.is_dir():
                    self.query_one("#compose", Input).value = ""
                    self.open_picker(candidate)
                    return

        reply_to = self.reply_to.id if self.reply_to is not None else None
        compose = self.query_one("#compose", Input)
        if self.attachment is not None:
            path = self.attachment
            compose.value = ""
            log.info(
                "отправка файла %d байт (ответ: %s)",
                self._file_size(path),
                reply_to is not None,
            )
            self.run_worker(
                self._send_file(chat_id, path, text, reply_to), group="send"
            )
            return
        if not text:
            return
        log.info("отправка: %d симв. (ответ: %s)", len(text), reply_to is not None)
        compose.value = ""
        self.run_worker(self._send(chat_id, text, reply_to), group="send")

    @staticmethod
    def path_from_text(text: str) -> Path | None:
        """Путь из перетащенного файла или вставленной строки (если это путь)."""
        value = text.strip().strip("\"'")
        if value.startswith("file://"):
            value = unquote(urlparse(value).path)
        if not value.startswith(("/", "~/")):
            return None
        try:
            return Path(value).expanduser()
        except (OSError, RuntimeError, ValueError):
            return None

    @staticmethod
    def _file_size(path: Path) -> int:
        try:
            return path.stat().st_size
        except OSError:
            return 0

    async def _send(self, chat_id: int, text: str, reply_to: int | None) -> None:
        try:
            await self.app.service.send_message(chat_id, text, reply_to=reply_to)
        except Exception as exc:  # noqa: BLE001
            log.warning("отправка в чат %s не удалась: %s", chat_id, type(exc).__name__)
            compose = self.query_one("#compose", Input)
            if not compose.value.strip():
                compose.value = text
            self.notify(describe_error(exc), severity="error", timeout=8)
            return
        log.info("отправлено в чат %s", chat_id)
        if self.reply_to is not None and self.reply_to.id == reply_to:
            self.cancel_reply()
        if self.current_chat == chat_id:
            await self.reload_messages()
            self.query_one("#compose", Input).focus()

    async def _send_file(
        self,
        chat_id: int,
        path: Path,
        caption: str,
        reply_to: int | None,
    ) -> None:
        name = path.name
        last_percent = [-1]

        async def progress(done: int, total: int) -> None:
            if total <= 0:
                return
            percent = min(100, int(done * 100 / total))
            if percent >= last_percent[0] + 5 or percent == 100:
                last_percent[0] = percent
                self._attach_status(f"Отправляю {escape(name)}: {percent}%")

        self._attach_status(f"Отправляю {escape(name)}…")
        try:
            await self.app.service.send_file(
                chat_id,
                path,
                caption=caption,
                reply_to=reply_to,
                progress=progress,
            )
        except Exception as exc:  # noqa: BLE001
            log.warning("отправка файла не удалась: %s", type(exc).__name__)
            self._attach_status(f"[red]Не отправлено[/red] · {escape(name)}")
            compose = self.query_one("#compose", Input)
            if caption and not compose.value.strip():
                compose.value = caption
            self.notify(describe_error(exc), severity="error", timeout=8)
            return
        log.info("файл отправлен в чат %s", chat_id)
        if self.attachment == path:
            self.cancel_attachment()
        if self.reply_to is not None and self.reply_to.id == reply_to:
            self.cancel_reply()
        if self.current_chat == chat_id:
            await self.reload_messages()
            self.query_one("#compose", Input).focus()

    # ------------------------------------------------------------ вложения

    def _attachment_markup(self) -> str:
        path = self.attachment
        if path is None:
            return ""
        return (
            f"📎 [b]{escape(path.name)}[/b] "
            f"[dim]· {format_size(self._file_size(path))}[/dim]"
        )

    def _attach_status(self, markup: str) -> None:
        self.query_one("#attach-text", Static).update(markup)

    def attach_file(self, path: Path) -> None:
        candidate = path.expanduser()
        try:
            if not candidate.is_file():
                self.notify("Это не файл", severity="warning", timeout=4)
                return
            size = candidate.stat().st_size
        except OSError as exc:
            self.notify(f"Не удалось открыть файл: {exc.strerror or exc}", severity="error")
            return
        self.attachment = candidate
        self._attach_status(self._attachment_markup())
        self.query_one("#attach-bar", Horizontal).display = True
        self.query_one("#compose", Input).focus()
        log.info("вложение выбрано: %d байт", size)

    def cancel_attachment(self) -> None:
        if self.attachment is not None:
            log.debug("вложение отменено")
        self.attachment = None
        self.query_one("#attach-bar", Horizontal).display = False

    def open_picker(self, start: Path | None = None) -> None:
        self.app.push_screen(
            FilePickerScreen(start or Path.home()), self.attachment_chosen
        )

    def attachment_chosen(self, path: Path | None) -> None:
        if path is not None:
            self.attach_file(Path(path))

    def action_attach_file(self) -> None:
        self.open_picker()

    @on(Button.Pressed, "#attach")
    def attach_clicked(self, event: Button.Pressed) -> None:
        self.action_attach_file()

    @on(Button.Pressed, "#attach-cancel")
    def attach_cancel_clicked(self, event: Button.Pressed) -> None:
        self.cancel_attachment()

    @on(MediaOpened)
    def open_media(self, event: MediaOpened) -> None:
        log.info("открываю картинку сообщения %s", event.message.id)
        self.app.push_screen(ImageViewer(event.message))

    # --------------------------------------------------------------- ответы

    @on(MessageView.Replied)
    async def start_reply(self, event: MessageView.Replied) -> None:
        log.info("ответ на сообщение %s", event.message.id)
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
        if self.reply_to is not None:
            log.debug("ответ отменён")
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
        log.info("нажимаю кнопку %s:%s в чате %s", row, col, chat_id)
        self.notify("Нажимаю кнопку…", timeout=2)
        try:
            await self.app.service.click_button(chat_id, message_id, row, col)
            # Даём боту немного времени обновить сообщение.
            await asyncio.sleep(0.7)
            if self.current_chat == chat_id:
                await self.reload_messages()
        except Exception as exc:  # noqa: BLE001
            log.warning("кнопка %s:%s: ошибка %s", row, col, type(exc).__name__)
            self.notify(describe_error(exc), severity="error", timeout=8)

    # ------------------------------------------------------ новые сообщения

    async def push_telegram_message(self, info: MessageInfo) -> None:
        """Вызывается из обработчика Telethon; безопасно передаём в UI."""
        self.post_message(IncomingMessage(info))

    async def on_incoming_message(self, message: IncomingMessage) -> None:
        info = message.info
        log.debug("новое сообщение в чате %s (id=%s)", info.chat_id, info.id)
        try:
            if self.current_chat is not None and abs(info.chat_id) == abs(self.current_chat):
                await self.query_one(MessageView).append(info)
                self.refresh_status()
            else:
                self.notify(f"Новое сообщение от {info.sender or '…'}", timeout=4)
        except Exception:  # noqa: BLE001 - событие не должно ронять экран
            log.exception("не удалось показать новое сообщение")

    async def push_read_update(self, chat_id: int, max_id: int) -> None:
        self.post_message(ReadUpdate(chat_id, max_id))

    async def on_read_update(self, message: ReadUpdate) -> None:
        log.debug("прочитано в чате %s до %s", message.chat_id, message.max_id)
        try:
            if self.current_chat is not None and abs(message.chat_id) == abs(self.current_chat):
                self.query_one(MessageView).mark_read(message.max_id)
                self.refresh_status()
        except Exception:  # noqa: BLE001 - событие не должно ронять экран
            log.exception("не удалось показать отметку «прочитано»")

    async def push_status_update(self, chat_id: int) -> None:
        self.post_message(StatusUpdate(chat_id))

    async def on_status_update(self, message: StatusUpdate) -> None:
        log.debug("статус изменился у %s", message.chat_id)
        try:
            if self.current_chat is not None and abs(message.chat_id) == abs(self.current_chat):
                self.refresh_status()
        except Exception:  # noqa: BLE001 - событие не должно ронять экран
            log.exception("не удалось обновить статус")

    # ------------------------------------------------------------- ввод мыши

    def on_key(self, event: events.Key) -> None:
        # Печатаемые символы в лог не пишем: это текст сообщений пользователя.
        if len(event.key) == 1:
            log.debug("нажата печатная клавиша")
        else:
            log.debug("клавиша %s", event.key)

    def on_click(self, event: events.Click) -> None:
        widget = event.widget
        log.debug(
            "клик по %s в %s, chain=%s",
            type(widget).__name__ if widget is not None else "?",
            (event.x, event.y),
            event.chain,
        )

    # ---------------------------------------------------------------- команды

    def action_reload_chats(self) -> None:
        self.run_worker(self._reload_chats_safe)

    async def _reload_chats_safe(self) -> None:
        try:
            await self.reload_chats()
        except Exception as exc:  # noqa: BLE001
            self.notify(describe_error(exc), severity="error", timeout=8)

    def action_focus_chats(self) -> None:
        if self.reply_to is not None:
            self.cancel_reply()
            return
        if self.attachment is not None:
            self.cancel_attachment()
            return
        self.query_one("#chats", ListView).focus()
