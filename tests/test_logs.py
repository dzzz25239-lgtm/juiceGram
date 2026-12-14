"""Проверка журнала работы: путь, запись и выключение."""

from __future__ import annotations

import logging

import pytest

from juicegram.logs import LOGGER_NAME, log, log_path, logging_enabled, setup_logging


@pytest.fixture
def logger_state():
    logger = logging.getLogger(LOGGER_NAME)
    saved = logger.handlers[:]
    logger.handlers.clear()
    yield logger
    for handler in logger.handlers:
        handler.close()
    logger.handlers[:] = saved


def test_log_path_uses_config_dir(config_dir) -> None:
    assert log_path() == config_dir / "juicegram.log"


def test_setup_logging_writes_file(config_dir, logger_state, monkeypatch) -> None:
    monkeypatch.delenv("JUICEGRAM_LOG", raising=False)
    path = setup_logging()
    assert path == config_dir / "juicegram.log"
    log.info("проверка записи")
    assert "проверка записи" in path.read_text(encoding="utf-8")


def test_logging_can_be_disabled(config_dir, logger_state, monkeypatch) -> None:
    monkeypatch.setenv("JUICEGRAM_LOG", "0")
    assert logging_enabled() is False
    assert setup_logging() is None
    assert not log_path().exists()


def test_main_log_path_flag(config_dir, logger_state, monkeypatch, capsys) -> None:
    from juicegram.app import main

    monkeypatch.setattr("sys.argv", ["juicegram", "--log-path"])
    main()
    assert str(log_path()) in capsys.readouterr().out
