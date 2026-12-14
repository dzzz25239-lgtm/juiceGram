"""Вспомогательные функции для вложений: размеры, подписи, кэш.

Здесь нет работы с сетью и картинками — только текст и файлы, чтобы это
можно было легко проверить тестами.
"""

from __future__ import annotations

from pathlib import Path

from .config import media_cache_dir

# Сколько места разрешаем занимать скачанным превью и файлам.
MEDIA_CACHE_LIMIT = 200 * 1024 * 1024
# Больше файлов в одном файловом окне не показываем: так список остаётся быстрым.
MAX_DIR_ENTRIES = 500


def format_size(size: int) -> str:
    """Размер файла по-человечески: «512 Б», «1,2 МБ»."""
    if size < 0:
        size = 0
    if size < 1024:
        return f"{size} Б"
    units = ("КБ", "МБ", "ГБ", "ТБ")
    value = float(size)
    for unit in units:
        value /= 1024
        if value < 1024 or unit == units[-1]:
            if value >= 100:
                return f"{value:.0f} {unit}"
            return f"{value:.1f}".replace(".", ",") + f" {unit}"
    return f"{size} Б"


def media_label(kind: str, name: str = "", size: int = 0) -> str:
    """Короткая подпись вложения для сообщения в списке."""
    if kind == "photo":
        return "🖼 фото"
    if kind == "sticker":
        return "🙂 стикер"
    if kind == "gif":
        return "🎞 GIF"
    if kind == "video":
        return "🎬 видео"
    if kind == "voice":
        return "🎤 голосовое"
    if kind == "audio":
        return "🎵 аудио"
    if kind == "file":
        title = name or "файл"
        suffix = f" ({format_size(size)})" if size else ""
        return f"📎 {title}{suffix}"
    return name or "вложение"


def is_image(kind: str, name: str = "", mime: str = "") -> bool:
    """Можно ли показать вложение как картинку блоками."""
    if kind == "photo":
        return True
    if kind not in {"file", "sticker"}:
        return False
    if mime.startswith("image/"):
        return True
    suffix = Path(name or "").suffix.lower()
    return suffix in {
        ".jpg",
        ".jpeg",
        ".png",
        ".gif",
        ".webp",
        ".bmp",
        ".tif",
        ".tiff",
        ".ico",
    }


def prune_media_cache(limit: int = MEDIA_CACHE_LIMIT) -> None:
    """Удаляет самые старые скачанные файлы, если кэш вырос больше лимита."""
    root = media_cache_dir()
    try:
        files = [entry for entry in root.iterdir() if entry.is_file()]
    except OSError:
        return
    sizes: list[tuple[float, int, Path]] = []
    total = 0
    for entry in files:
        try:
            stat = entry.stat()
        except OSError:
            continue
        sizes.append((stat.st_mtime, stat.st_size, entry))
        total += stat.st_size
    if total <= limit:
        return
    sizes.sort()
    for _, size, entry in sizes:
        if total <= limit:
            break
        try:
            entry.unlink()
        except OSError:
            continue
        total -= size
