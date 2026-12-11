"""Обёртка над Telethon: вход в аккаунт, чаты, сообщения, inline-кнопки.

Вся работа с Telegram живёт здесь, чтобы интерфейс не знал деталей Telethon.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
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
from telethon.tl.types import User

from . import __version__
from .config import Config, session_path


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

    @property
    def is_empty(self) -> bool:
        return not self.text and not self.buttons and not self.has_media


class TelegramService:
    def __init__(self, config: Config) -> None:
        self.config = config
        self.client: TelegramClient | None = None
        self._entities: dict[int, Any] = {}
        self._names: dict[int, str] = {}

    # ------------------------------------------------------------------ вход

    async def connect(self) -> TelegramClient:
        """Создаёт клиент Telethon (один раз) и подключается к Telegram."""
        if self.client is not None:
            if not self.client.is_connected():
                await self.client.connect()
            return self.client

        if not self.config.is_complete():
            raise RuntimeError("В конфиге нет api_id, api_hash или номера телефона")

        session_path().parent.mkdir(parents=True, exist_ok=True)
        self.client = self._make_client()
        await self.client.connect()
        self._protect_session_file()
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
        return bool(await client.is_user_authorized())

    async def request_code(self) -> None:
        """Просит Telegram прислать код подтверждения на телефон."""
        client = await self.connect()
        await client.send_code_request(self.config.phone)

    async def sign_in_code(self, code: str) -> bool:
        """Вход по коду. True — вошли, False — нужен пароль 2FA."""
        client = await self.connect()
        try:
            await client.sign_in(phone=self.config.phone, code=code.strip())
            return True
        except SessionPasswordNeededError:
            return False

    async def sign_in_password(self, password: str) -> None:
        client = await self.connect()
        await client.sign_in(password=password)

    # ------------------------------------------------------------ вход по QR

    async def qr_login(self) -> Any:
        """Создаёт новый QR-код для входа (Telethon QRLogin)."""
        client = await self.connect()
        return await client.qr_login()

    def qr_url(self, qr: Any) -> str:
        return getattr(qr, "url", "") or ""

    async def wait_qr(self, qr: Any, timeout: float | None = None) -> str:
        """Ждёт сканирования: "ok", "timeout" (код устарел) или "password" (2FA)."""
        try:
            await qr.wait(timeout=timeout)
            return "ok"
        except TimeoutError:
            return "timeout"
        except SessionPasswordNeededError:
            return "password"

    async def recreate_qr(self, qr: Any) -> None:
        await qr.recreate()

    async def close(self) -> None:
        if self.client is not None:
            try:
                await self.client.disconnect()
            finally:
                self.client = None

    # ------------------------------------------------------------------ чаты

    async def get_chats(self, limit: int = 100) -> list[ChatInfo]:
        client = await self.connect()
        dialogs = await client.get_dialogs(limit=limit)
        chats: list[ChatInfo] = []
        for dialog in dialogs:
            self._entities[dialog.id] = dialog.entity
            chats.append(
                ChatInfo(
                    id=dialog.id,
                    title=dialog.name or str(dialog.id),
                    unread=getattr(dialog, "unread_count", 0) or 0,
                )
            )
        return chats

    async def get_messages(self, chat_id: int, limit: int = 50) -> list[MessageInfo]:
        client = await self.connect()
        entity = await self._entity(chat_id)
        raw = await client.get_messages(entity, limit=limit)
        messages = [await self.to_message_info(message) for message in reversed(raw)]
        return [message for message in messages if not message.is_empty]

    async def send_message(self, chat_id: int, text: str) -> None:
        client = await self.connect()
        entity = await self._entity(chat_id)
        await client.send_message(entity, text, parse_mode=None)

    async def click_button(self, chat_id: int, message_id: int, row: int, col: int) -> None:
        """Нажимает inline-кнопку бота (это и есть главная функция клиента)."""
        client = await self.connect()
        entity = await self._entity(chat_id)
        message = await client.get_messages(entity, ids=message_id)
        if message is None:
            raise RuntimeError("Сообщение с этой кнопкой уже не найдено")
        await message.click(row, col)

    def listen(self, callback: Callable[[MessageInfo], Awaitable[None]]) -> None:
        """Подписывается на новые входящие сообщения."""
        if self.client is None:
            return

        async def handler(event: events.NewMessage.Event) -> None:
            await callback(await self.to_message_info(event.message))

        self.client.add_event_handler(handler, events.NewMessage(incoming=True))

    # --------------------------------------------------------------- конвертация

    async def to_message_info(self, message: Any) -> MessageInfo:
        buttons = [
            [getattr(button, "text", "") or "…" for button in row]
            for row in (getattr(message, "buttons", None) or [])
        ]
        text = message.text or ""
        has_media = message.media is not None
        if has_media and not text:
            text = "[вложение]"
        return MessageInfo(
            id=message.id,
            chat_id=message.chat_id or 0,
            sender=await self._sender_name(message),
            text=text,
            time=message.date.astimezone().strftime("%H:%M"),
            out=bool(message.out),
            buttons=buttons,
            has_media=has_media,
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
                sender = await self.client.get_entity(user_id)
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

    async def _entity(self, chat_id: int) -> Any:
        entity = self._entities.get(chat_id)
        if entity is None:
            client = await self.connect()
            entity = await client.get_entity(chat_id)
            self._entities[chat_id] = entity
        return entity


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
    if isinstance(error, ConnectionError):
        return "Нет соединения с Telegram. Проверьте интернет"
    return str(error) or error.__class__.__name__
