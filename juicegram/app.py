"""Точка входа juiceGram: приложение Textual и переключение экранов."""

from __future__ import annotations

import asyncio
import os
import shutil
import sys
import time
import traceback

from textual.app import App

from . import __version__
from .config import load_config
from .logs import log, log_path, setup_logging
from .media import prune_media_cache
from .telegram import TelegramService
from .ui import LoginScreen, MainScreen, QrScreen, SetupScreen


def _memory_mb() -> str:
    """Сколько памяти занимает процесс, в мегабайтах (для логов)."""
    try:
        with open("/proc/self/statm", encoding="ascii") as handle:
            pages = int(handle.read().split()[1])
        return f"{pages * os.sysconf('SC_PAGE_SIZE') / (1024 * 1024):.1f}"
    except (OSError, ValueError, IndexError):
        return "?"


class JuiceGramApp(App[None]):
    CSS_PATH = "app.tcss"
    TITLE = "juiceGram"

    def __init__(self) -> None:
        super().__init__()
        self.cfg = load_config()
        self.service = TelegramService(self.cfg)
        self._watchdog: asyncio.Task[None] | None = None

    def on_mount(self) -> None:
        # Textual 8 включает «eager»-задачи ради скорости, но Telethon 1.46
        # с ними ломается: его фоновые циклы отправки/приёма стартуют раньше,
        # чем выставляется флаг подключения, и сразу завершаются, из-за чего
        # клиент навсегда замирает на первом запросе. Возвращаем обычные задачи.
        loop = asyncio.get_running_loop()
        loop.set_task_factory(None)
        loop.set_exception_handler(self._log_loop_error)
        self._watchdog = asyncio.create_task(self._watch_responsiveness())
        log.info("интерфейс запущен, размер терминала %dx%d", *self.size)
        # Вход по QR-коду — самый простой путь; код из Telegram доступен
        # кнопкой на экране QR.
        if self.cfg.is_complete():
            self.push_screen(QrScreen())
        else:
            self.push_screen(SetupScreen())

    async def on_unmount(self) -> None:
        log.info("интерфейс закрывается")
        if self._watchdog is not None:
            self._watchdog.cancel()
        try:
            await self.service.close()
        except Exception:  # noqa: BLE001 - при выходе ошибка уже не важна
            log.exception("ошибка при отключении от Telegram")

    def _handle_exception(self, error: Exception) -> None:
        """Textual при необработанной ошибке закрывается — сохраняем причину."""
        log.error(
            "необработанная ошибка интерфейса: %s\n%s",
            error,
            "".join(traceback.format_exception(error)).strip(),
        )
        super()._handle_exception(error)

    # ------------------------------------------------------------------ логи

    async def _watch_responsiveness(self) -> None:
        """Раз в секунду проверяет, что интерфейс не завис, и пишет это в лог."""
        interval = 1.0
        last = time.monotonic()
        ticks = 0
        while True:
            await asyncio.sleep(interval)
            now = time.monotonic()
            lag = now - last - interval
            last = now
            if lag >= 1.0:
                log.warning("интерфейс не отвечал %.1f с, состояние задач:", lag)
                self._log_tasks()
            ticks += 1
            if ticks % 60 == 0:
                try:
                    widgets = sum(1 for _ in self.screen.walk_children())
                except Exception:  # noqa: BLE001 - диагностика не должна падать
                    widgets = -1
                log.info(
                    "жив: задач %d, виджетов %d, память %s МБ",
                    len(asyncio.all_tasks()),
                    widgets,
                    _memory_mb(),
                )

    @staticmethod
    def _log_tasks() -> None:
        """Пишет в лог, что сейчас делает каждая незавершённая задача."""
        current = asyncio.current_task()
        for task in asyncio.all_tasks():
            if task is current or task.done():
                continue
            try:
                stack = "".join(
                    "".join(traceback.format_stack(frame))
                    for frame in task.get_stack(limit=4)
                ).strip()
            except Exception:  # noqa: BLE001 - диагностика не должна падать
                stack = ""
            log.warning("  задача %s\n%s", task.get_name(), stack or "  (нет стека)")

    @staticmethod
    def _log_loop_error(loop: asyncio.AbstractEventLoop, context: dict) -> None:
        """Пишет в лог ошибки фоновых задач, которые иначе теряются."""
        message = context.get("message") or "ошибка в фоновой задаче"
        exception = context.get("exception")
        if exception is not None:
            details = "".join(traceback.format_exception(exception)).strip()
            log.error("%s\n%s", message, details)
        else:
            log.error("%s: %s", message, context)

    # --------------------------------------------------- переключение экранов

    def reload_config(self) -> None:
        """Перечитывает конфиг и создаёт новый клиент Telegram."""
        log.info("конфиг перечитан")
        self.cfg = load_config()
        self.service = TelegramService(self.cfg)

    def show_login(self) -> None:
        log.info("экран: вход по коду")
        self.switch_screen(LoginScreen())

    def show_qr(self) -> None:
        log.info("экран: вход по QR-коду")
        self.switch_screen(QrScreen())

    def show_main(self) -> None:
        log.info("экран: чаты")
        self.switch_screen(MainScreen())


def main() -> None:
    """Запуск приложения. `juicegram --version` печатает версию и выходит."""
    if "--log-path" in sys.argv:
        print(log_path())
        return
    if "--version" in sys.argv or "-V" in sys.argv:
        print(f"juiceGram {__version__}")
        return

    setup_logging()
    prune_media_cache()
    size = shutil.get_terminal_size(fallback=(80, 24))
    log.info(
        "=== juiceGram %s: запуск, Python %s, %s, терминал %dx%d ===",
        __version__,
        sys.version.split()[0],
        sys.platform,
        size.columns,
        size.lines,
    )
    try:
        JuiceGramApp().run()
    except BaseException as exc:  # noqa: BLE001 - нужно записать причину падения
        log.exception("приложение упало: %s", exc)
        raise
    finally:
        log.info("=== juiceGram: выход ===")


if __name__ == "__main__":
    main()
