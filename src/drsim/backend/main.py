"""FastAPI application factory."""

from importlib.metadata import version

from fastapi import FastAPI

from drsim.backend.api import health
from drsim.backend.config import Settings


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build a new application, loading settings from the environment if none are given.

    Also works as a Uvicorn factory: ``uvicorn --factory drsim.backend.main:create_app``.
    """
    app = FastAPI(
        title="Disaster Response Simulator",
        version=version("disaster-response-simulator"),
    )
    app.state.settings = Settings() if settings is None else settings
    app.include_router(health.router)
    return app
