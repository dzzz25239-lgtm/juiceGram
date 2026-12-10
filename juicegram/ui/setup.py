"""Первый запуск: ввод api_id, api_hash и номера телефона."""

from __future__ import annotations

from textual.app import ComposeResult
from textual.containers import Horizontal, VerticalScroll
from textual.screen import Screen
from textual.widgets import Button, Footer, Header, Input, Label, Static

from ..config import Config, normalize_phone, parse_api_id, save_config


class SetupScreen(Screen[None]):
    """Экран, который видит пользователь при самом первом запуске."""

    def compose(self) -> ComposeResult:
        yield Header()
        with VerticalScroll(id="setup"):
            yield Label("Добро пожаловать в juiceGram", classes="title")
            yield Label(
                "Нужны api_id и api_hash вашего приложения Telegram. "
                "Получить их можно на my.telegram.org → API development tools. "
                "Это личные данные, они сохранятся только на этом компьютере.",
                classes="hint",
            )
            yield Label("api_id", classes="field")
            yield Input(placeholder="например 1234567", id="api_id")
            yield Label("api_hash", classes="field")
            yield Input(placeholder="32 символа, например 0123abcd…", id="api_hash")
            yield Label("Номер телефона", classes="field")
            yield Input(placeholder="+7 999 123-45-67", id="phone")
            with Horizontal(classes="buttons"):
                yield Button("Сохранить и продолжить", id="save", variant="primary")
            yield Static("", id="error", classes="error")
        yield Footer()

    def on_mount(self) -> None:
        config = self.app.cfg
        if config.api_id:
            self.query_one("#api_id", Input).value = str(config.api_id)
        if config.api_hash:
            self.query_one("#api_hash", Input).value = config.api_hash
        if config.phone:
            self.query_one("#phone", Input).value = config.phone

        for field in ("api_id", "api_hash", "phone"):
            widget = self.query_one(f"#{field}", Input)
            if not widget.value:
                widget.focus()
                break
        else:
            self.query_one("#save", Button).focus()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "save":
            self.save()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self.save()

    def save(self) -> None:
        error = self.query_one("#error", Static)
        api_id_input = self.query_one("#api_id", Input)
        api_hash_input = self.query_one("#api_hash", Input)
        phone_input = self.query_one("#phone", Input)

        try:
            api_id = parse_api_id(api_id_input.value)
        except ValueError as exc:
            error.update(str(exc))
            api_id_input.focus()
            return

        api_hash = api_hash_input.value.strip()
        if len(api_hash) < 10:
            error.update("api_hash выглядит слишком коротким — скопируйте его целиком")
            api_hash_input.focus()
            return

        phone = normalize_phone(phone_input.value)
        if len(phone) < 8:
            error.update("Введите номер телефона, как в Telegram, например +7 999 123-45-67")
            phone_input.focus()
            return

        config = Config(api_id=api_id, api_hash=api_hash, phone=phone)
        try:
            save_config(config)
        except OSError as exc:
            error.update(f"Не удалось сохранить конфиг: {exc}")
            return

        self.app.reload_config()
        # Сразу показываем QR-код: отсканировать телефоном проще всего.
        self.app.show_qr()
