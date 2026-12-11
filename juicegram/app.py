"""Точка входа juiceGram: приложение Textual и переключение экранов."""

from __future__ import annotations

import asyncio
import sys

from textual.app import App

from . import __version__
from .config import load_config
from .telegram import TelegramService
from .ui import LoginScreen, MainScreen, QrScreen, SetupScreen


class JuiceGramApp(App[None]):
    CSS_PATH = "app.tcss"
    TITLE = "juiceGram"

    def __init__(self) -> None:
        super().__init__()
        self.cfg = load_config()
        self.service = TelegramService(self.cfg)

    def on_mount(self) -> None:
        # Textual 8 включает «eager»-задачи ради скорости, но Telethon 1.46
        # с ними ломается: его фоновые циклы отправки/приёма стартуют раньше,
        # чем выставляется флаг подключения, и сразу завершаются, из-за чего
        # клиент навсегда замирает на первом запросе. Возвращаем обычные задачи.
        asyncio.get_running_loop().set_task_factory(None)
        # Вход по QR-коду — самый простой путь; код из Telegram доступен
        # кнопкой на экране QR.
        if self.cfg.is_complete():
            self.push_screen(QrScreen())
        else:
            self.push_screen(SetupScreen())

    async def on_unmount(self) -> None:
        try:
            await self.service.close()
        except Exception:  # noqa: BLE001 - при выходе ошибка уже не важна
            pass

    # --------------------------------------------------- переключение экранов

    def reload_config(self) -> None:
        """Перечитывает конфиг и создаёт новый клиент Telegram."""
        self.cfg = load_config()
        self.service = TelegramService(self.cfg)

    def show_login(self) -> None:
        self.switch_screen(LoginScreen())

    def show_qr(self) -> None:
        self.switch_screen(QrScreen())

    def show_main(self) -> None:
        self.switch_screen(MainScreen())


def main() -> None:
    """Запуск приложения. `juicegram --version` печатает версию и выходит."""
    if "--version" in sys.argv or "-V" in sys.argv:
        print(f"juiceGram {__version__}")
        return
    JuiceGramApp().run()


if __name__ == "__main__":
    main()
