"""Вход в Telegram: код из Telegram и, если включено, пароль 2FA."""

from __future__ import annotations

from textual import work
from textual.app import ComposeResult
from textual.containers import Horizontal, VerticalScroll
from textual.screen import Screen
from textual.widgets import Button, Footer, Header, Input, Label, Static

from ..logs import log
from ..telegram import describe_error


class LoginScreen(Screen[None]):
    def compose(self) -> ComposeResult:
        yield Header()
        with VerticalScroll(id="login"):
            yield Label("Вход в Telegram", classes="title")
            yield Label("Подключаюсь к Telegram…", id="status", classes="status")
            yield Label("Код подтверждения", classes="field")
            yield Input(placeholder="код из Telegram или SMS", id="code")
            yield Label("Пароль двухфакторной защиты (если включён)", classes="field")
            yield Input(placeholder="пароль 2FA", password=True, id="password", disabled=True)
            with Horizontal(classes="buttons"):
                yield Button("Получить код", id="resend")
                yield Button("Войти", id="sign-in", variant="primary")
                yield Button("Войти по QR-коду", id="qr-login")
            yield Static("", id="error", classes="error")
        yield Footer()

    def on_mount(self) -> None:
        log.info("экран входа по коду")
        self.resume_session()

    @work(exclusive=True)
    async def resume_session(self) -> None:
        """Если сессия уже есть — сразу в чаты, иначе просто ждём ввода."""
        service = self.app.service
        try:
            if await service.is_authorized():
                self.app.show_main()
                return
        except Exception as exc:  # noqa: BLE001
            self.set_error(describe_error(exc))
            return
        self.set_status(
            "Нажмите «Получить код», чтобы войти по коду из Telegram, "
            "или «Войти по QR-коду» и отсканируйте код телефоном."
        )

    # ------------------------------------------------------------------ код

    @work(exclusive=True)
    async def request_code(self) -> None:
        service = self.app.service
        try:
            if await service.is_authorized():
                self.app.show_main()
                return
            await service.request_code()
        except Exception as exc:  # noqa: BLE001 - показываем пользователю текст
            self.set_error(describe_error(exc))
            return

        self.set_status(f"Код отправлен на {self.app.cfg.phone}. Введите его ниже.")
        self.query_one("#code", Input).focus()

    @work(exclusive=True)
    async def sign_in(self) -> None:
        service = self.app.service
        code_input = self.query_one("#code", Input)
        password_input = self.query_one("#password", Input)
        code = code_input.value.strip()

        try:
            if code:
                self.set_status("Проверяю код…")
                if await service.sign_in_code(code):
                    self.app.show_main()
                    return
                self.ask_password()
                return

            if password_input.disabled or not password_input.value:
                self.set_error("Введите код из Telegram")
                code_input.focus()
                return

            self.set_status("Проверяю пароль…")
            await service.sign_in_password(password_input.value)
        except Exception as exc:  # noqa: BLE001
            self.set_error(describe_error(exc))
            return

        self.app.show_main()

    # ------------------------------------------------------------------ ui

    def ask_password(self) -> None:
        self.query_one("#password", Input).disabled = False
        self.query_one("#status", Label).update(
            "Включена двухфакторная защита. Введите пароль ниже и нажмите «Войти»."
        )
        self.query_one("#password", Input).focus()

    def set_status(self, text: str) -> None:
        self.query_one("#status", Label).update(text)
        self.query_one("#error", Static).update("")

    def set_error(self, text: str) -> None:
        self.query_one("#error", Static).update(text)

    # --------------------------------------------------------------- события

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "sign-in":
            self.sign_in()
        elif event.button.id == "resend":
            self.set_status("Запрашиваю код…")
            self.request_code()
        elif event.button.id == "qr-login":
            self.app.show_qr()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self.sign_in()
