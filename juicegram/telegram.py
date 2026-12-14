"""Обёртка над Telethon: вход в аккаунт, чаты, сообщения, inline-кнопки.

Вся работа с Telegram живёт здесь, чтобы интерфейс не знал деталей Telethon.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from telethon import TelegramClient, events
from telethon.errors import (
    ApiIdInvalidError,
    FloodWaitError,
    PasswordHashInvalidError,
    PhoneCodeExpiredError,
    PhoneCodeInvalidError,
    SessionPasswordNeededError,
)
from telethon.tl.types import (
    MessageMediaDocument,
    MessageMediaPhoto,
    User,
    UserStatusLastMonth,
    UserStatusLastWeek,
    UserStatusOffline,
    UserStatusOnline,
    UserStatusRecently,
)

from . import __version__
from .config import Config, media_cache_dir, session_path
from .logs import log

# Сколько ждём ответа Telegram, чтобы интерфейс не замирал навсегда.
CONNECT_TIMEOUT = 45.0
REQUEST_TIMEOUT = 30.0
CLOSE_TIMEOUT = 10.0
MEDIA_TIMEOUT = 120.0
# Отправка большого файла может идти долго: не обрываем её через полминуты.
SEND_FILE_TIMEOUT = 30 * 60.0
# Одновременно качаем не больше трёх картинок, чтобы не забить канал.
MEDIA_DOWNLOADS = 3


@asynccontextmanager
async def trace(what: str) -> AsyncIterator[None]:
    """Пишет в лог начало и конец операции вместе с её длительностью."""
    started = time.monotonic()
    log.debug("%s: начало", what)
    try:
        yield
    except asyncio.CancelledError:
        log.debug("%s: отменено через %.0f мс", what, _ms(started))
        raise
    except Exception as exc:
        log.warning("%s: ошибка %s через %.0f мс", what, type(exc).__name__, _ms(started))
        raise
    else:
        log.debug("%s: готово за %.0f мс", what, _ms(started))


def _ms(started: float) -> float:
    return (time.monotonic() - started) * 1000


@dataclass
class ChatInfo:
    """Чат в списке слева."""

    id: int
    title: str
    unread: int = 0


@dataclass
class MessageInfo:
    """Сообщение, уже подготовленное к показу в интерфейсе."""

    id: int
    chat_id: int
    sender: str
    text: str
    time: str
    out: bool = False
    buttons: list[list[str]] = field(default_factory=list)
    has_media: bool = False
    # Вид вложения: photo, file, video, audio, voice, sticker, gif или other.
    media_kind: str = ""
    media_name: str = ""
    media_size: int = 0
    media_mime: str = ""
    # None — статус прочтения в этом чате не показывается (группы, каналы).
    read: bool | None = None
    reply_to_id: int | None = None
    reply_preview: str = ""

    @property
    def is_empty(self) -> bool:
        return not self.text and not self.buttons and not self.media_kind


def detect_media(message: Any) -> tuple[str, str, int, str]:
    """Возвращает вид, имя, размер и тип вложения у сообщения Telethon."""
    media = getattr(message, "media", None)
    if isinstance(media, MessageMediaPhoto):
        kind = "photo"
    elif isinstance(media, MessageMediaDocument):
        if getattr(message, "sticker", None):
            kind = "sticker"
        elif getattr(message, "gif", None):
            kind = "gif"
        elif getattr(message, "video_note", None) or getattr(message, "video", None):
            kind = "video"
        elif getattr(message, "voice", None):
            kind = "voice"
        elif getattr(message, "audio", None):
            kind = "audio"
        else:
            kind = "file"
    elif media is not None:
        # Опросы, контакты, геометки и прочее: показываем хотя бы пометку.
        kind = "other"
    else:
        return "", "", 0, ""

    file = getattr(message, "file", None)
    name = str(getattr(file, "name", "") or "")
    size = int(getattr(file, "size", 0) or 0)
    mime = str(getattr(file, "mime_type", "") or "")
    return kind, name, size, mime


class TelegramService:
    def __init__(self, config: Config) -> None:
        self.config = config
        self.client: TelegramClient | None = None
        self._entities: dict[int, Any] = {}
        self._names: dict[int, str] = {}
        # Максимальный id нашего сообщения, которое прочитал собеседник.
        self._read_outbox: dict[int, int] = {}
        # В каких чатах вообще можно показывать «прочитано» (личные переписки).
        self._read_tracked: dict[int, bool] = {}
        # Последний известный статус «в сети / был(а)» по каждому пользователю.
        self._statuses: dict[int, Any] = {}
        self._media_semaphore = asyncio.Semaphore(MEDIA_DOWNLOADS)

    # ------------------------------------------------------------------ вход

    async def connect(self) -> TelegramClient:
        """Создаёт клиент Telethon (один раз) и подключается к Telegram."""
        if self.client is not None:
            if not self.client.is_connected():
                log.info("соединение с Telegram потеряно, переподключаюсь")
                async with trace("переподключение"):
                    await asyncio.wait_for(self.client.connect(), CONNECT_TIMEOUT)
            return self.client

        if not self.config.is_complete():
            raise RuntimeError("В конфиге нет api_id, api_hash или номера телефона")

        session_path().parent.mkdir(parents=True, exist_ok=True)
        self.client = self._make_client()
        async with trace("подключение к Telegram"):
            await asyncio.wait_for(self.client.connect(), CONNECT_TIMEOUT)
        self._protect_session_file()
        log.info("подключение к Telegram установлено")
        return self.client

    def _make_client(self) -> TelegramClient:
        """Создаёт клиента Telethon. Отдельно от connect — чтобы это тестировать."""
        return TelegramClient(
            str(session_path()),
            int(self.config.api_id or 0),
            self.config.api_hash,
            device_model="juiceGram",
            system_version="Linux",
            app_version=__version__,
        )

    @staticmethod
    def _protect_session_file() -> None:
        """Файл сессии — это ключ доступа к аккаунту, прячем его от чужих глаз."""
        for suffix in ("", "-journal"):
            path = session_path().with_name(session_path().name + suffix)
            try:
                path.chmod(0o600)
            except OSError:
                pass

    async def is_authorized(self) -> bool:
        client = await self.connect()
        async with trace("проверка входа"):
            result = bool(
                await asyncio.wait_for(client.is_user_authorized(), REQUEST_TIMEOUT)
            )
        log.info("вход в аккаунт: %s", "да" if result else "нет")
        return result

    async def request_code(self) -> None:
        """Просит Telegram прислать код подтверждения на телефон."""
        client = await self.connect()
        async with trace("запрос кода"):
            await asyncio.wait_for(
                client.send_code_request(self.config.phone), REQUEST_TIMEOUT
            )

    async def sign_in_code(self, code: str) -> bool:
        """Вход по коду. True — вошли, False — нужен пароль 2FA."""
        client = await self.connect()
        async with trace("вход по коду"):
            try:
                await asyncio.wait_for(
                    client.sign_in(phone=self.config.phone, code=code.strip()),
                    REQUEST_TIMEOUT,
                )
                return True
            except SessionPasswordNeededError:
                return False

    async def sign_in_password(self, password: str) -> None:
        client = await self.connect()
        async with trace("вход по паролю 2FA"):
            await asyncio.wait_for(client.sign_in(password=password), REQUEST_TIMEOUT)

    # ------------------------------------------------------------ вход по QR

    async def qr_login(self) -> Any:
        """Создаёт новый QR-код для входа (Telethon QRLogin)."""
        client = await self.connect()
        async with trace("получение QR-кода"):
            return await asyncio.wait_for(client.qr_login(), REQUEST_TIMEOUT)

    def qr_url(self, qr: Any) -> str:
        return getattr(qr, "url", "") or ""

    async def wait_qr(self, qr: Any, timeout: float | None = None) -> str:
        """Ждёт сканирования: "ok", "timeout" (код устарел) или "password" (2FA)."""
        async with trace("ожидание сканирования QR"):
            try:
                await qr.wait(timeout=timeout)
                return "ok"
            except TimeoutError:
                return "timeout"
            except SessionPasswordNeededError:
                return "password"

    async def recreate_qr(self, qr: Any) -> None:
        async with trace("обновление QR-кода"):
            await asyncio.wait_for(qr.recreate(), REQUEST_TIMEOUT)

    async def close(self) -> None:
        if self.client is not None:
            try:
                async with trace("отключение от Telegram"):
                    await asyncio.wait_for(self.client.disconnect(), CLOSE_TIMEOUT)
            finally:
                self.client = None

    # ------------------------------------------------------------------ чаты

    async def get_chats(self, limit: int = 100) -> list[ChatInfo]:
        client = await self.connect()
        async with trace(f"список чатов (лимит {limit})"):
            dialogs = await asyncio.wait_for(
                client.get_dialogs(limit=limit), REQUEST_TIMEOUT
            )
        chats: list[ChatInfo] = []
        for dialog in dialogs:
            self._entities[dialog.id] = dialog.entity
            is_person = bool(dialog.is_user) and not getattr(dialog.entity, "is_self", False)
            self._read_tracked[dialog.id] = is_person
            if is_person:
                self._read_outbox[dialog.id] = (
                    getattr(dialog.dialog, "read_outbox_max_id", 0) or 0
                )
            chats.append(
                ChatInfo(
                    id=dialog.id,
                    title=dialog.name or str(dialog.id),
                    unread=getattr(dialog, "unread_count", 0) or 0,
                )
            )
        log.info("получено чатов: %d", len(chats))
        return chats

    async def get_messages(self, chat_id: int, limit: int = 50) -> list[MessageInfo]:
        async with trace(f"сообщения чата {chat_id} (лимит {limit})"):
            client = await self.connect()
            entity = await self._entity(chat_id)
            raw = await asyncio.wait_for(
                client.get_messages(entity, limit=limit), REQUEST_TIMEOUT
            )
            quotes = await self._reply_quotes(raw, entity)
            messages = [
                await self.to_message_info(message, quotes) for message in reversed(raw)
            ]
            result = [message for message in messages if not message.is_empty]
        log.debug("чат %s: показано сообщений %d", chat_id, len(result))
        return result

    async def send_message(
        self, chat_id: int, text: str, reply_to: int | None = None
    ) -> None:
        async with trace(f"отправка сообщения в чат {chat_id} ({len(text)} симв.)"):
            client = await self.connect()
            entity = await self._entity(chat_id)
            await asyncio.wait_for(
                client.send_message(entity, text, parse_mode=None, reply_to=reply_to),
                REQUEST_TIMEOUT,
            )

    async def send_file(
        self,
        chat_id: int,
        path: Path,
        caption: str = "",
        reply_to: int | None = None,
        progress: Callable[[int, int], Awaitable[None]] | None = None,
    ) -> None:
        """Отправляет файл или картинку, при необходимости с подписью."""
        try:
            size = path.stat().st_size
        except OSError as exc:
            raise RuntimeError("Файл не найден или недоступен") from exc
        async with trace(f"отправка файла в чат {chat_id} ({size} байт)"):
            client = await self.connect()
            entity = await self._entity(chat_id)
            await asyncio.wait_for(
                client.send_file(
                    entity,
                    str(path),
                    caption=caption or None,
                    parse_mode=None,
                    reply_to=reply_to,
                    progress_callback=progress,
                ),
                SEND_FILE_TIMEOUT,
            )

    async def download_media(
        self, chat_id: int, message_id: int, *, full: bool = False
    ) -> Path | None:
        """Скачивает вложение сообщения в кэш и возвращает путь к файлу.

        `full=False` просит уменьшенное превью (его достаточно для показа
        блоками), `full=True` — исходный файл для увеличения картинки.
        """
        async with self._media_semaphore:
            client = await self.connect()
            entity = await self._entity(chat_id)
            async with trace(f"поиск вложения сообщения {message_id}"):
                message = await asyncio.wait_for(
                    client.get_messages(entity, ids=message_id), REQUEST_TIMEOUT
                )
            if message is None or getattr(message, "media", None) is None:
                return None
            kind, name, size, _mime = detect_media(message)
            if not kind or kind == "other":
                return None

            suffix = ".jpg"
            if full:
                original = Path(name or "").suffix
                if original and original[1:].isalnum() and len(original) <= 8:
                    suffix = original.lower()
                elif kind == "photo":
                    suffix = ".jpg"
                else:
                    suffix = ".bin"

            directory = media_cache_dir()
            try:
                directory.mkdir(parents=True, exist_ok=True)
            except OSError:
                return None
            target = directory / (
                f"{abs(chat_id)}_{message_id}_{'full' if full else 'thumb'}{suffix}"
            )
            try:
                if target.is_file() and target.stat().st_size > 0:
                    return target
            except OSError:
                pass

            log.debug(
                "скачиваю вложение %s (%s, %d байт)",
                message_id,
                "полное" if full else "превью",
                size,
            )
            try:
                async with trace(
                    f"скачивание вложения {message_id} ({'полное' if full else 'превью'})"
                ):
                    result = await asyncio.wait_for(
                        client.download_media(
                            message,
                            file=str(target),
                            thumb=None if full else -1,
                        ),
                        MEDIA_TIMEOUT,
                    )
            except Exception:
                try:
                    if target.is_file() and target.stat().st_size == 0:
                        target.unlink()
                except OSError:
                    pass
                raise
            if not result:
                try:
                    if target.is_file() and target.stat().st_size == 0:
                        target.unlink()
                except OSError:
                    pass
                return None
            return Path(result)

    async def click_button(self, chat_id: int, message_id: int, row: int, col: int) -> None:
        """Нажимает inline-кнопку бота (это и есть главная функция клиента)."""
        async with trace(
            f"нажатие кнопки {row}:{col} в чате {chat_id}, сообщение {message_id}"
        ):
            client = await self.connect()
            entity = await self._entity(chat_id)
            message = await asyncio.wait_for(
                client.get_messages(entity, ids=message_id), REQUEST_TIMEOUT
            )
            if message is None:
                raise RuntimeError("Сообщение с этой кнопкой уже не найдено")
            await asyncio.wait_for(message.click(row, col), REQUEST_TIMEOUT)

    def listen(self, callback: Callable[[MessageInfo], Awaitable[None]]) -> None:
        """Подписывается на новые входящие сообщения."""
        if self.client is None:
            return

        async def handler(event: events.NewMessage.Event) -> None:
            log.debug(
                "новое сообщение chat=%s id=%s",
                getattr(event.message, "chat_id", None),
                getattr(event.message, "id", None),
            )
            quotes: dict[int, str] = {}
            if getattr(event.message, "reply_to_msg_id", None):
                try:
                    entity = await self._entity(event.message.chat_id)
                    quotes = await self._reply_quotes([event.message], entity)
                except Exception:  # noqa: BLE001 - цитата не критична
                    quotes = {}
            await callback(await self.to_message_info(event.message, quotes))

        self.client.add_event_handler(handler, events.NewMessage(incoming=True))

    def listen_reads(
        self, callback: Callable[[int, int], Awaitable[None]]
    ) -> None:
        """Сообщает, когда собеседник прочитал наши сообщения."""
        if self.client is None:
            return

        async def handler(event: events.MessageRead.Event) -> None:
            chat_id = event.chat_id
            if chat_id is None or not event.max_id:
                return
            log.debug("прочитано chat=%s max_id=%s", chat_id, event.max_id)
            if event.max_id > self._read_outbox.get(chat_id, 0):
                self._read_outbox[chat_id] = event.max_id
            await callback(chat_id, event.max_id)

        self.client.add_event_handler(handler, events.MessageRead)

    def listen_statuses(self, callback: Callable[[int], Awaitable[None]]) -> None:
        """Сообщает, когда у пользователя меняется статус «в сети / не в сети»."""
        if self.client is None:
            return

        async def handler(event: events.UserUpdate.Event) -> None:
            if event.status is None or event.user_id is None:
                return
            log.debug("статус user=%s %s", event.user_id, type(event.status).__name__)
            self._statuses[event.user_id] = event.status
            await callback(event.user_id)

        self.client.add_event_handler(handler, events.UserUpdate)

    async def get_status(self, chat_id: int) -> str:
        """Строка «в сети» / «был(а) в 13:57:07» для личной переписки."""
        async with trace(f"статус чата {chat_id}"):
            entity = await self._entity(chat_id)
            status = self._statuses.get(chat_id) or getattr(entity, "status", None)
            result = describe_user_status(status)
        return result

    # --------------------------------------------------------------- конвертация

    async def to_message_info(
        self, message: Any, quotes: dict[int, str] | None = None
    ) -> MessageInfo:
        buttons = [
            [getattr(button, "text", "") or "…" for button in row]
            for row in (getattr(message, "buttons", None) or [])
        ]
        text = message.text or ""
        kind, media_name, media_size, media_mime = detect_media(message)
        chat_id = message.chat_id or 0
        reply_to = getattr(message, "reply_to_msg_id", None)
        read: bool | None = None
        if message.out and self._read_tracked.get(chat_id, False):
            read = message.id <= self._read_outbox.get(chat_id, 0)
        return MessageInfo(
            id=message.id,
            chat_id=chat_id,
            sender=await self._sender_name(message),
            text=text,
            time=message.date.astimezone().strftime("%H:%M"),
            out=bool(message.out),
            buttons=buttons,
            has_media=bool(kind),
            media_kind=kind,
            media_name=media_name,
            media_size=media_size,
            media_mime=media_mime,
            read=read,
            reply_to_id=reply_to,
            reply_preview=(quotes or {}).get(reply_to, ""),
        )

    async def _sender_name(self, message: Any) -> str:
        if message.out:
            return "Вы"
        user_id = message.sender_id
        if user_id is None:
            return ""
        if user_id in self._names:
            return self._names[user_id]

        sender = getattr(message, "sender", None)
        if sender is None:
            try:
                async with trace(f"имя отправителя {user_id}"):
                    sender = await asyncio.wait_for(
                        self.client.get_entity(user_id), REQUEST_TIMEOUT
                    )
            except Exception:  # noqa: BLE001 - имя не критично
                sender = None

        name = ""
        if isinstance(sender, User):
            parts = [sender.first_name or "", sender.last_name or ""]
            name = " ".join(part for part in parts if part).strip()
            if not name and sender.username:
                name = f"@{sender.username}"
        elif sender is not None:
            name = getattr(sender, "title", "") or ""

        name = name or str(user_id)
        self._names[user_id] = name
        return name

    async def _reply_quotes(self, messages: list[Any], entity: Any) -> dict[int, str]:
        """Короткие цитаты для сообщений-ответов: «Имя: текст»."""
        ids = {
            getattr(message, "reply_to_msg_id", None)
            for message in messages
        }
        ids.discard(None)
        if not ids:
            return {}
        try:
            async with trace(f"цитаты на {len(ids)} сообщ."):
                fetched = await asyncio.wait_for(
                    self.client.get_messages(entity, ids=sorted(ids)), REQUEST_TIMEOUT
                )
        except Exception:  # noqa: BLE001 - цитата не критична
            return {}
        if not isinstance(fetched, list):
            fetched = [fetched]
        quotes: dict[int, str] = {}
        for quoted in fetched:
            if quoted is None:
                continue
            text = " ".join((quoted.text or "").split())
            if not text and quoted.media is not None:
                text = "[вложение]"
            sender = await self._sender_name(quoted)
            quotes[quoted.id] = f"{sender}: {text}" if sender else text
        return quotes

    async def _entity(self, chat_id: int) -> Any:
        entity = self._entities.get(chat_id)
        if entity is None:
            client = await self.connect()
            async with trace(f"загрузка чата {chat_id}"):
                entity = await asyncio.wait_for(
                    client.get_entity(chat_id), REQUEST_TIMEOUT
                )
            self._entities[chat_id] = entity
        return entity


def describe_user_status(status: Any) -> str:
    """Человеческая строка о том, когда человек был в сети."""
    if isinstance(status, UserStatusOnline):
        return "в сети"
    if isinstance(status, UserStatusRecently):
        return "был(а) недавно"
    if isinstance(status, UserStatusLastWeek):
        return "был(а) на этой неделе"
    if isinstance(status, UserStatusLastMonth):
        return "был(а) в этом месяце"
    if isinstance(status, UserStatusOffline) and status.was_online is not None:
        when = status.was_online.astimezone()
        now = datetime.now().astimezone()
        clock = when.strftime("%H:%M:%S")
        if when.date() == now.date():
            return f"был(а) в {clock}"
        if when.date() == (now - timedelta(days=1)).date():
            return f"был(а) вчера в {clock}"
        return f"был(а) {when.strftime('%d.%m.%Y')} в {clock}"
    return ""


def describe_error(error: BaseException) -> str:
    """Понятный по-русски текст ошибки вместо технического трейсбека."""
    if isinstance(error, ApiIdInvalidError):
        return "Telegram не принял api_id/api_hash. Проверьте данные на my.telegram.org"
    if isinstance(error, PhoneCodeInvalidError):
        return "Неверный код подтверждения"
    if isinstance(error, PhoneCodeExpiredError):
        return "Код устарел. Запросите новый"
    if isinstance(error, SessionPasswordNeededError):
        return "Нужен пароль двухфакторной защиты (2FA)"
    if isinstance(error, PasswordHashInvalidError):
        return "Неверный пароль 2FA"
    if isinstance(error, FloodWaitError):
        return f"Слишком много попыток. Подождите {error.seconds} секунд"
    if isinstance(error, TimeoutError):
        return "Telegram не отвечает. Проверьте интернет и попробуйте ещё раз"
    if isinstance(error, ConnectionError):
        return "Нет соединения с Telegram. Проверьте интернет"
    return str(error) or error.__class__.__name__
