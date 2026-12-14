"""Запись логов juiceGram в файл.

Логи нужны, чтобы находить причины зависаний: в них видно каждое действие,
время ответа Telegram и моменты, когда интерфейс переставал отвечать.
Писать их можно выключить переменной окружения JUICEGRAM_LOG=0.
"""

from __future__ import annotations

import logging
import os
from logging.handlers import RotatingFileHandler
from pathlib import Path

from .config import config_dir

LOGGER_NAME = "juicegram"
LOG_FILENAME = "juicegram.log"
LOG_LIMIT_BYTES = 2_000_000


def log_path() -> Path:
    """Путь к файлу логов."""
    return config_dir() / LOG_FILENAME


def logging_enabled() -> bool:
    """Логи включены, если JUICEGRAM_LOG не равен 0/off/no/false."""
    value = os.environ.get("JUICEGRAM_LOG", "1").strip().lower()
    return value not in {"0", "off", "no", "false"}


def setup_logging() -> Path | None:
    """Включает запись логов в файл. Возвращает путь или None, если выключено."""
    logger = logging.getLogger(LOGGER_NAME)
    if logger.handlers:
        return log_path() if logging_enabled() else None
    if not logging_enabled():
        logger.addHandler(logging.NullHandler())
        return None

    path = log_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(
            path,
            maxBytes=LOG_LIMIT_BYTES,
            backupCount=2,
            encoding="utf-8",
        )
    except OSError:
        logger.addHandler(logging.NullHandler())
        return None

    handler.setFormatter(
        logging.Formatter(
            "%(asctime)s.%(msecs)03d %(levelname)-5s %(message)s",
            "%Y-%m-%d %H:%M:%S",
        )
    )
    logger.addHandler(handler)
    logger.setLevel(logging.DEBUG)
    logger.propagate = False
    return path


log = logging.getLogger(LOGGER_NAME)
