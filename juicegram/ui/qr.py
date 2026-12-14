"""Экран входа по QR-коду: сканируем телефоном и входим без кода из SMS."""

from __future__ import annotations

from typing import Any

import qrcode
from textual import work
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import Screen
from textual.widgets import Button, Footer, Header, Input, Label, Static

from ..logs import log
from ..telegram import describe_error


def render_qr(data: str, border: int = 4) -> str:
    """Рисует QR-код символами для терминала (два модуля в одной строке)."""
    box = qrcode.QRCode(
        border=border,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
    )
    box.add_data(data)
    box.make(fit=True)
    matrix = box.get_matrix()

    lines: list[str] = []
    for y in range(0, len(matrix), 2):
        top = matrix[y]
        bottom = matrix[y + 1] if y + 1 < len(matrix) else [False] * len(top)
        chars: list[str] = []
        for x, top_dark in enumerate(top):
            bottom_dark = bottom[x]
            if top_dark and bottom_dark:
                chars.append("█")
            elif top_dark:
                chars.append("▀")
            elif bottom_dark:
                chars.append("▄")
            else:
                chars.append(" ")
        lines.append("".join(chars))
    return "\n".join(lines)


class QrScreen(Screen[None]):
    def __init__(self, **kwargs: object) -> None:
        super().__init__(**kwargs)
        self._qr: Any = None

    def compose(self) -> ComposeResult:
        yield Header()
        with VerticalScroll(id="qr"):
            with Horizontal(id="qr-body"):
                yield Static("Готовлю код…", id="qr-code", classes="qr", markup=False)
                with Vertical(id="qr-side"):
                    yield Label("Вход по QR-коду", classes="title")
                    yield Label(
                        "Telegram на телефоне → Настройки → Устройства → "
                        "Подключить устройство.",
                        classes="hint",
                    )
                    yield Label("", id="qr-status", classes="status")
                    yield Label(
                        "Пароль 2FA (если включён)",
                        id="qr-password-label",
                        classes="field",
                    )
                    yield Input(
                        placeholder="пароль 2FA",
                        password=True,
                        id="qr-password",
                        disabled=True,
                    )
                    with Horizontal(classes="buttons"):
                        yield Button("Обновить код", id="qr-refresh")
                        yield Button("Код из Telegram", id="qr-use-code")
                    yield Static("", id="qr-error", classes="error")
        yield Footer()

    def on_mount(self) -> None:
        self.start()

    # -------------------------------------------------------------------- код

    @work(exclusive=True, group="qr-login")
    async def start(self) -> None:
        log.info("QR-вход: запрашиваю код")
        service = self.app.service
        try:
            self.set_status("Подключаюсь к Telegram…")
            if await service.is_authorized():
                self.app.show_main()
                return
            self.set_status("Запрашиваю QR-код у Telegram…")
            self._qr = await service.qr_login()
        except Exception as exc:  # noqa: BLE001
            log.warning("QR-вход: ошибка %s", type(exc).__name__)
            self.set_error(describe_error(exc))
            return

        log.info("QR-вход: код получен, жду сканирования")
        await self._cycle()

    async def _cycle(self) -> None:
        service = self.app.service
        self.update_code()
        while self.is_attached:
            try:
                result = await service.wait_qr(self._qr)
            except Exception as exc:  # noqa: BLE001
                log.warning("QR-вход: ожидание прервано (%s)", type(exc).__name__)
                self.set_error(describe_error(exc))
                return
            if not self.is_attached:
                log.debug("QR-вход: экран закрыт, ожидание прекращено")
                return
            if result == "ok":
                log.info("QR-вход: код отсканирован")
                self.app.show_main()
                return
            if result == "password":
                log.info("QR-вход: нужен пароль 2FA")
                self.ask_password()
                return
            log.debug("QR-вход: код устарел, обновляю")
            try:
                await service.recreate_qr(self._qr)
            except Exception as exc:  # noqa: BLE001
                log.warning("QR-вход: не удалось обновить код (%s)", type(exc).__name__)
                self.set_error(describe_error(exc))
                return
            self.update_code()

    def update_code(self) -> None:
        service = self.app.service
        url = service.qr_url(self._qr)
        if not url:
            self.set_error("Telegram не выдал код, попробуйте ещё раз")
            return
        self.query_one("#qr-code", Static).update(render_qr(url))
        self.set_status("Жду сканирования… код обновляется автоматически")

    # -------------------------------------------------------------- пароль 2FA

    def ask_password(self) -> None:
        self.query_one("#qr-password-label", Label).update(
            "Нужен пароль двухфакторной защиты — введите его ниже"
        )
        self.query_one("#qr-password", Input).disabled = False
        self.set_status("Включена двухфакторная защита")
        self.query_one("#qr-password", Input).focus()

    @work(exclusive=True, group="qr-login")
    async def sign_in_password(self) -> None:
        password = self.query_one("#qr-password", Input).value
        if not password:
            self.set_error("Введите пароль 2FA")
            return
        try:
            await self.app.service.sign_in_password(password)
        except Exception as exc:  # noqa: BLE001
            self.set_error(describe_error(exc))
            return
        self.app.show_main()

    # ------------------------------------------------------------------ ui

    def set_status(self, text: str) -> None:
        self.query_one("#qr-status", Label).update(text)
        self.query_one("#qr-error", Static).update("")

    def set_error(self, text: str) -> None:
        self.query_one("#qr-error", Static).update(text)
        if self.is_attached:
            self.query_one("#qr", VerticalScroll).scroll_end()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "qr-refresh":
            self.set_status("Готовлю новый код…")
            self.start()
        elif event.button.id == "qr-use-code":
            self.app.show_login()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == "qr-password":
            self.sign_in_password()
