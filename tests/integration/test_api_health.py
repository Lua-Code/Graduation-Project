import os
import subprocess
import sys
import tomllib
from pathlib import Path

import httpx2
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from drsim.backend import __main__ as launcher
from drsim.backend import main as app_module
from drsim.backend.api.schemas import HealthResponse
from drsim.backend.config import Settings
from drsim.backend.main import create_app
from drsim.shared.schemas import ContractModel

ROOT = Path(__file__).resolve().parents[2]
SETTING_NAMES = {"APP_ENV", "API_HOST", "API_PORT"}
DATABASE_PREFIXES = ("DATABASE", "POSTGRES", "PG")


@pytest.fixture(autouse=True)
def isolated_environment(monkeypatch, tmp_path):
    """Hide the developer's settings, database variables and .env file from every test."""
    for name in list(os.environ):
        if name.upper() in SETTING_NAMES or name.upper().startswith(DATABASE_PREFIXES):
            monkeypatch.delenv(name)
    monkeypatch.chdir(tmp_path)


@pytest.fixture
def client():
    with TestClient(create_app()) as test_client:
        yield test_client


def set_invalid_environment(monkeypatch) -> None:
    monkeypatch.setenv("APP_ENV", "invalid")
    monkeypatch.setenv("API_HOST", " ")
    monkeypatch.setenv("API_PORT", "0")


# ---------- application factory ----------


def test_create_app_with_defaults_needs_no_dotenv_or_database():
    assert not Path(".env").exists()
    app = create_app()
    assert isinstance(app, FastAPI)
    assert app.state.settings == Settings(
        app_env="development", api_host="127.0.0.1", api_port=8000
    )


def test_create_app_reads_environment_when_called(monkeypatch):
    monkeypatch.setenv("API_PORT", "9001")
    assert create_app().state.settings.api_port == 9001


def test_each_call_creates_an_independent_app():
    first, second = create_app(), create_app()
    assert first is not second

    @first.get("/only-on-first")
    def only_on_first() -> None: ...

    with TestClient(first) as first_client, TestClient(second) as second_client:
        assert first_client.get("/only-on-first").status_code == 200
        assert second_client.get("/only-on-first").status_code == 404


def test_explicit_settings_are_reused_without_reading_environment(monkeypatch):
    settings = Settings(app_env="test", api_host="localhost", api_port=9000)
    set_invalid_environment(monkeypatch)

    app = create_app(settings)

    assert app.state.settings is settings
    with TestClient(app) as test_client:
        assert test_client.get("/health").status_code == 200


def test_invalid_environment_fails_app_creation(monkeypatch):
    set_invalid_environment(monkeypatch)
    with pytest.raises(ValidationError) as exc_info:
        create_app()
    assert {error["loc"] for error in exc_info.value.errors()} == {
        ("app_env",),
        ("api_host",),
        ("api_port",),
    }


# ---------- health endpoint ----------


def test_health_returns_ok_consistently(client):
    assert isinstance(client, httpx2.Client)
    for _ in range(3):
        response = client.get("/health")
        assert response.status_code == 200
        assert response.headers["content-type"] == "application/json"
        assert response.json() == {"status": "ok"}


def test_health_rejects_post(client):
    assert client.post("/health").status_code == 405


def test_unknown_route_returns_404(client):
    assert client.get("/unknown").status_code == 404


@pytest.mark.parametrize(
    "data",
    [{}, {"status": "error"}, {"status": None}, {"status": "ok", "extra": 1}],
)
def test_health_response_rejects_invalid_data(data):
    with pytest.raises(ValidationError):
        HealthResponse.model_validate(data)


def test_health_response_is_an_immutable_contract_model():
    response = HealthResponse(status="ok")
    assert isinstance(response, ContractModel)
    with pytest.raises(ValidationError):
        response.status = "ok"


# ---------- documentation ----------


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
def test_documentation_is_available(client, path):
    assert client.get(path).status_code == 200


def test_openapi_metadata_matches_project(client):
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    info = client.get("/openapi.json").json()["info"]
    assert info["title"] == "Disaster Response Simulator"
    assert info["version"] == project["version"]


def test_openapi_describes_health_contract(client):
    spec = client.get("/openapi.json").json()

    assert set(spec["paths"]["/health"]) == {"get"}
    operation = spec["paths"]["/health"]["get"]
    assert operation["summary"] == "Liveness check"
    assert "does not check" in operation["description"]
    assert "requestBody" not in operation
    assert "security" not in operation
    assert operation["responses"]["200"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/HealthResponse"
    }

    schema = spec["components"]["schemas"]["HealthResponse"]
    assert set(schema["properties"]) == {"status"}
    assert schema["properties"]["status"]["const"] == "ok"
    assert schema["required"] == ["status"]
    assert schema["additionalProperties"] is False


# ---------- native launcher ----------


@pytest.fixture
def uvicorn_calls(monkeypatch):
    """Record uvicorn.run calls instead of opening a socket."""
    calls = []
    monkeypatch.setattr(launcher.uvicorn, "run", lambda app, **kwargs: calls.append((app, kwargs)))
    return calls


def test_launcher_uses_one_validated_configuration(monkeypatch, uvicorn_calls):
    monkeypatch.setenv("API_HOST", "0.0.0.0")
    monkeypatch.setenv("API_PORT", "9005")
    loaded = []

    def load_settings() -> Settings:
        loaded.append(Settings())
        return loaded[-1]

    monkeypatch.setattr(launcher, "Settings", load_settings)
    monkeypatch.setattr(app_module, "Settings", lambda: pytest.fail("settings loaded twice"))

    launcher.main()

    [(app, kwargs)] = uvicorn_calls
    assert len(loaded) == 1
    assert isinstance(app, FastAPI)
    assert app.state.settings is loaded[0]
    assert kwargs["host"] == "0.0.0.0"
    assert kwargs["port"] == 9005
    assert kwargs["workers"] == 1
    assert not kwargs.get("reload", False)
    with TestClient(app) as test_client:
        assert test_client.get("/health").json() == {"status": "ok"}


@pytest.mark.parametrize(
    ("name", "value"), [("APP_ENV", "invalid"), ("API_HOST", " "), ("API_PORT", "0")]
)
def test_invalid_configuration_prevents_server_start(monkeypatch, uvicorn_calls, name, value):
    monkeypatch.setenv(name, value)
    with pytest.raises(ValidationError):
        launcher.main()
    assert uvicorn_calls == []


# ---------- import and architecture safety (fresh processes) ----------

FORBIDDEN_MODULES = """
import sys
forbidden = ("drsim.simulation", "drsim.ai", "drsim.evaluation", "drsim.backend.db",
             "sqlalchemy", "psycopg", "psycopg2", "asyncpg")
loaded = [m for m in sys.modules if any(m == f or m.startswith(f + ".") for f in forbidden)]
assert not loaded, loaded
"""


def run_in_fresh_process(code: str) -> None:
    result = subprocess.run(
        [sys.executable, "-B", "-W", "error", "-c", code],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr


def test_imports_have_no_side_effects(monkeypatch):
    set_invalid_environment(monkeypatch)
    run_in_fresh_process(
        """
import uvicorn
def fail(*args, **kwargs): raise AssertionError("server started during import")
uvicorn.run = fail
import drsim.backend.main
import drsim.backend.__main__
"""
        + FORBIDDEN_MODULES
    )


def test_module_command_starts_app_without_domain_or_database_modules(monkeypatch):
    monkeypatch.setenv("API_PORT", "9006")
    run_in_fresh_process(
        """
import runpy
import uvicorn
from fastapi.testclient import TestClient
calls = []
uvicorn.run = lambda app, **kwargs: calls.append((app, kwargs))
runpy.run_module("drsim.backend", run_name="__main__", alter_sys=True)
[(app, kwargs)] = calls
assert kwargs["port"] == 9006
with TestClient(app) as client:
    assert client.get("/health").json() == {"status": "ok"}
"""
        + FORBIDDEN_MODULES
    )
