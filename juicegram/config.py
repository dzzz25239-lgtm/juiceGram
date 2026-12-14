"""Локальный конфиг juiceGram: api_id, api_hash и номер телефона.

Файлы лежат в ~/.config/juicegram/ (или в каталоге из переменной
JUICEGRAM_CONFIG_DIR). Секреты можно также передавать через переменные
окружения: TELEGRAM_API_ID, TELEGRAM_API_HASH, TELEGRAM_PHONE.
"""

from __future__ import annotations

import json
import os
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

APP_NAME = "juicegram"


def config_dir() -> Path:
    """Каталог с конфигом и сессией Telegram."""
    override = os.environ.get("JUICEGRAM_CONFIG_DIR")
    if override:
        return Path(override).expanduser()
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg).expanduser() if xdg else Path.home() / ".config"
    return base / APP_NAME


def config_path() -> Path:
    return config_dir() / "config.toml"


def cache_dir() -> Path:
    """Каталог для временных файлов: превью картинок и скачанных вложений."""
    override = os.environ.get("JUICEGRAM_CACHE_DIR")
    if override:
        return Path(override).expanduser()
    xdg = os.environ.get("XDG_CACHE_HOME")
    base = Path(xdg).expanduser() if xdg else Path.home() / ".cache"
    return base / APP_NAME


def media_cache_dir() -> Path:
    """Сюда складываются картинки из переписки, чтобы не качать их повторно."""
    return cache_dir() / "media"


def session_path() -> Path:
    """Файл сессии Telethon (сюда сохраняется авторизация)."""
    return config_dir() / "session"


@dataclass(frozen=True)
class Config:
    api_id: int | None = None
    api_hash: str = ""
    phone: str = ""

    def is_complete(self) -> bool:
        """Хватает ли данных, чтобы пробовать войти в аккаунт."""
        return bool(self.api_id and self.api_hash and self.phone)


def parse_api_id(text: str) -> int:
    """Превращает ввод пользователя в api_id (только цифры)."""
    value = text.strip()
    if not value:
        raise ValueError("Укажите api_id")
    try:
        api_id = int(value)
    except ValueError as exc:
        raise ValueError("api_id должен состоять только из цифр") from exc
    if api_id <= 0:
        raise ValueError("api_id должен быть положительным числом")
    return api_id


def normalize_phone(text: str) -> str:
    """Убирает пробелы, скобки и дефисы, оставляя + и цифры."""
    cleaned = re.sub(r"[\s()\-]", "", text.strip())
    if not cleaned.startswith("+"):
        cleaned = "+" + cleaned
    return cleaned


def load_config(path: Path | None = None) -> Config:
    """Читает конфиг из файла и накладывает значения из переменных окружения."""
    target = path or config_path()
    data: dict[str, object] = {}
    if target.exists():
        with target.open("rb") as handle:
            data = tomllib.load(handle)

    api_id: int | None = data.get("api_id") if isinstance(data.get("api_id"), int) else None
    api_hash = data.get("api_hash") if isinstance(data.get("api_hash"), str) else ""
    phone = data.get("phone") if isinstance(data.get("phone"), str) else ""

    env_id = os.environ.get("TELEGRAM_API_ID", "").strip()
    if env_id.isdigit():
        api_id = int(env_id)
    env_hash = os.environ.get("TELEGRAM_API_HASH", "").strip()
    if env_hash:
        api_hash = env_hash
    env_phone = os.environ.get("TELEGRAM_PHONE", "").strip()
    if env_phone:
        phone = env_phone

    return Config(api_id=api_id, api_hash=api_hash, phone=phone)


def save_config(config: Config, path: Path | None = None) -> Path:
    """Записывает конфиг с правами 0600 (читать может только владелец)."""
    target = path or config_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        target.parent.chmod(0o700)
    except OSError:
        pass

    lines = [
        "# Конфиг juiceGram. Это личный файл, не публикуйте его.",
        f"api_id = {int(config.api_id or 0)}",
        f"api_hash = {json.dumps(config.api_hash)}",
        f"phone = {json.dumps(config.phone)}",
        "",
    ]

    temp = target.with_suffix(".tmp")
    temp.write_text("\n".join(lines), encoding="utf-8")
    try:
        temp.chmod(0o600)
    except OSError:
        pass
    temp.replace(target)
    return target
