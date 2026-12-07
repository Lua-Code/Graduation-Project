import os
import runpy
from pathlib import Path

import pytest
from pydantic import ValidationError

from drsim.backend import config
from drsim.backend.config import Settings

SETTING_NAMES = {"APP_ENV", "API_HOST", "API_PORT"}


@pytest.fixture(autouse=True)
def isolated_environment(monkeypatch, tmp_path):
    """Hide the developer's environment variables and .env file from every test."""
    # Settings matches names case-insensitively, so remove every casing.
    for name in list(os.environ):
        if name.upper() in SETTING_NAMES:
            monkeypatch.delenv(name)
    monkeypatch.chdir(tmp_path)


def write_dotenv(text: str) -> None:
    Path(".env").write_text(text, encoding="utf-8")


def assert_rejected(field: str) -> None:
    with pytest.raises(ValidationError) as exc_info:
        Settings()
    assert [error["loc"] for error in exc_info.value.errors()] == [(field,)]


# ---------- defaults and isolation ----------


def test_defaults_without_dotenv_file():
    assert not Path(".env").exists()
    assert Settings().model_dump() == {
        "app_env": "development",
        "api_host": "127.0.0.1",
        "api_port": 8000,
    }


def test_environment_is_isolated(tmp_path):
    assert Path.cwd() == tmp_path
    assert not SETTING_NAMES & {name.upper() for name in os.environ}


# ---------- app_env ----------


@pytest.mark.parametrize("value", ["development", "test", "production"])
def test_valid_app_env(monkeypatch, value):
    monkeypatch.setenv("APP_ENV", value)
    assert Settings().app_env == value


@pytest.mark.parametrize("value", ["", " ", "staging", "PRODUCTION"])
def test_invalid_app_env(monkeypatch, value):
    monkeypatch.setenv("APP_ENV", value)
    assert_rejected("app_env")


# ---------- api_host ----------


@pytest.mark.parametrize("value", ["0.0.0.0", "::1", "localhost", "api.example.test"])
def test_api_host_from_environment(monkeypatch, value):
    monkeypatch.setenv("API_HOST", value)
    assert Settings().api_host == value


def test_api_host_strips_surrounding_whitespace(monkeypatch):
    monkeypatch.setenv("API_HOST", "  localhost\t")
    assert Settings().api_host == "localhost"


@pytest.mark.parametrize("value", ["", "   ", "\t"])
def test_blank_api_host(monkeypatch, value):
    monkeypatch.setenv("API_HOST", value)
    assert_rejected("api_host")


# ---------- api_port ----------


@pytest.mark.parametrize(("value", "expected"), [("1", 1), ("9000", 9000), ("65535", 65535)])
def test_api_port_from_environment(monkeypatch, value, expected):
    monkeypatch.setenv("API_PORT", value)
    port = Settings().api_port
    assert port == expected
    assert type(port) is int


@pytest.mark.parametrize(
    "value", ["0", "-1", "65536", "", "http", "80a", "8000.5", "true", "false"]
)
def test_invalid_api_port(monkeypatch, value):
    monkeypatch.setenv("API_PORT", value)
    assert_rejected("api_port")


def test_fractional_api_port_argument():
    with pytest.raises(ValidationError):
        Settings(api_port=8000.5)


@pytest.mark.parametrize("value", [True, False])
def test_boolean_api_port_argument(value):
    with pytest.raises(ValidationError, match="not a boolean") as exc_info:
        Settings(api_port=value)
    assert [error["loc"] for error in exc_info.value.errors()] == [("api_port",)]


# ---------- constructor arguments ----------


def test_valid_constructor_arguments():
    values = {"app_env": "test", "api_host": "localhost", "api_port": 9000}
    assert Settings(**values).model_dump() == values


def test_unknown_constructor_argument():
    with pytest.raises(ValidationError) as exc_info:
        Settings(api_prt=9000)
    assert [(error["loc"], error["type"]) for error in exc_info.value.errors()] == [
        (("api_prt",), "extra_forbidden")
    ]


# ---------- sources and precedence ----------


def test_reads_dotenv_from_working_directory():
    write_dotenv("APP_ENV=production\nAPI_HOST=bücher.example\nAPI_PORT=9001\n")
    assert Settings().model_dump() == {
        "app_env": "production",
        "api_host": "bücher.example",  # non-ASCII proves the file is read as UTF-8
        "api_port": 9001,
    }


def test_dotenv_byte_order_mark_does_not_hide_first_variable():
    Path(".env").write_text("API_PORT=9001\nAPI_HOST=from-dotenv\n", encoding="utf-8-sig")
    settings = Settings()
    assert settings.api_port == 9001
    assert settings.api_host == "from-dotenv"


def test_invalid_dotenv_value_is_rejected():
    write_dotenv("API_PORT=0\n")
    assert_rejected("api_port")


def test_environment_overrides_dotenv(monkeypatch):
    write_dotenv("API_HOST=from-dotenv\nAPI_PORT=9001\n")
    monkeypatch.setenv("API_PORT", "9002")
    settings = Settings()
    assert settings.api_port == 9002
    assert settings.api_host == "from-dotenv"


def test_constructor_overrides_environment_and_dotenv(monkeypatch):
    write_dotenv("API_PORT=9001\n")
    monkeypatch.setenv("API_PORT", "9002")
    assert Settings(api_port=9003).api_port == 9003


@pytest.mark.parametrize(
    ("field", "default", "dotenv", "environment", "argument"),
    [
        ("app_env", "development", "test", "production", "development"),
        ("api_host", "127.0.0.1", "from-dotenv", "from-environment", "from-argument"),
        ("api_port", 8000, 9001, 9002, 9003),
    ],
)
def test_precedence_and_fallback(monkeypatch, field, default, dotenv, environment, argument):
    """Remove one source at a time; each new instance must see the change (no caching)."""
    name = field.upper()
    write_dotenv(f"{name}={dotenv}\n")
    monkeypatch.setenv(name, str(environment))

    first = Settings(**{field: argument})
    assert getattr(first, field) == argument
    assert getattr(Settings(), field) == environment

    monkeypatch.delenv(name)
    assert getattr(Settings(), field) == dotenv

    Path(".env").unlink()
    assert getattr(Settings(), field) == default
    assert getattr(first, field) == argument  # existing instances do not change


def test_unrelated_dotenv_keys_are_ignored():
    write_dotenv("UNRELATED_KEY=value\nAPI_KEY=value\nAPI_PORT=9001\n")
    settings = Settings()
    assert settings.api_port == 9001
    assert set(settings.model_dump()) == {"app_env", "api_host", "api_port"}


# ---------- import behaviour ----------


def test_import_does_not_evaluate_environment(monkeypatch):
    monkeypatch.setenv("APP_ENV", "invalid")

    # Runs the module source afresh without replacing the already imported module.
    namespace = runpy.run_path(config.__file__)

    with pytest.raises(ValidationError):
        namespace["Settings"]()
