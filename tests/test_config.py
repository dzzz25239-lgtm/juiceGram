"""Тесты конфига: разбор api_id, сохранение, права на файл, переменные окружения."""

from __future__ import annotations

import os
import stat

import pytest

from juicegram.config import (
    Config,
    config_dir,
    config_path,
    load_config,
    normalize_phone,
    parse_api_id,
    save_config,
    session_path,
)


def test_parse_api_id_ok() -> None:
    assert parse_api_id(" 1234567 ") == 1234567


@pytest.mark.parametrize("value", ["", "   ", "abc", "-5", "0", "12.3"])
def test_parse_api_id_bad(value: str) -> None:
    with pytest.raises(ValueError):
        parse_api_id(value)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("+7 999 123-45-67", "+79991234567"),
        ("8 (999) 123-45-67", "+89991234567"),
        ("79991234567", "+79991234567"),
    ],
)
def test_normalize_phone(raw: str, expected: str) -> None:
    assert normalize_phone(raw) == expected


def test_config_roundtrip(tmp_path) -> None:
    path = tmp_path / "sub" / "config.toml"
    original = Config(api_id=123, api_hash="0123456789abcdef", phone="+79990000000")
    save_config(original, path)

    loaded = load_config(path)
    assert loaded == original
    assert loaded.is_complete()


def test_config_file_permissions(tmp_path) -> None:
    path = tmp_path / "config.toml"
    save_config(Config(api_id=1, api_hash="x" * 32, phone="+7"), path)

    mode = stat.S_IMODE(os.stat(path).st_mode)
    assert mode == 0o600
    assert stat.S_IMODE(os.stat(path.parent).st_mode) == 0o700


def test_missing_config_is_incomplete(tmp_path) -> None:
    loaded = load_config(tmp_path / "нет-такого-файла.toml")
    assert loaded == Config()
    assert not loaded.is_complete()


def test_env_override(tmp_path, monkeypatch) -> None:
    path = tmp_path / "config.toml"
    save_config(Config(api_id=1, api_hash="old", phone="+70000000000"), path)

    monkeypatch.setenv("TELEGRAM_API_ID", "42")
    monkeypatch.setenv("TELEGRAM_API_HASH", "newhash")
    monkeypatch.setenv("TELEGRAM_PHONE", "+71111111111")

    loaded = load_config(path)
    assert loaded == Config(api_id=42, api_hash="newhash", phone="+71111111111")


def test_config_dir_override(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("JUICEGRAM_CONFIG_DIR", str(tmp_path / "jg"))
    assert config_dir() == tmp_path / "jg"
    assert config_path().name == "config.toml"
    assert session_path().name == "session"
