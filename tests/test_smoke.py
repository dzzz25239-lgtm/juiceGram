"""Простые проверки, что пакет и экраны импортируются."""

from __future__ import annotations


def test_app_imports() -> None:
    from juicegram.app import JuiceGramApp

    assert JuiceGramApp.CSS_PATH == "app.tcss"


def test_screens_import() -> None:
    from juicegram.ui import LoginScreen, MainScreen, MessageView, QrScreen, SetupScreen

    assert {LoginScreen, MainScreen, MessageView, QrScreen, SetupScreen}


def test_telegram_service_import() -> None:
    from juicegram.telegram import ChatInfo, MessageInfo, TelegramService

    info = MessageInfo(id=1, chat_id=2, sender="A", text="", time="10:00")
    assert info.is_empty
    assert TelegramService is not None
    assert ChatInfo(id=1, title="x").unread == 0


def test_version_flag(capsys, monkeypatch) -> None:
    import sys

    from juicegram.app import main

    monkeypatch.setattr(sys, "argv", ["juicegram", "--version"])
    main()
    assert "juiceGram" in capsys.readouterr().out
