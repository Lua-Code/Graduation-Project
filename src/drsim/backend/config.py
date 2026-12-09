"""Typed backend settings, read from the environment when ``Settings()`` is called."""

from typing import Annotated, Literal

from pydantic import Field, StringConstraints, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Backend configuration.

    Precedence, highest first: constructor arguments, OS environment variables, an
    optional ``.env`` file in the process working directory, then the defaults below.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="forbid",  # reject misspelled constructor arguments
        dotenv_filtering="only_existing",  # .env may hold variables meant for other tools
    )

    app_env: Literal["development", "test", "production"] = "development"
    # Surrounding whitespace is stripped, so a whitespace-only host is rejected as empty.
    api_host: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)] = "127.0.0.1"
    api_port: Annotated[int, Field(ge=1, le=65535)] = 8000

    @field_validator("api_port", mode="before")
    @classmethod
    def reject_boolean_port(cls, value: object) -> object:
        # Pydantic would otherwise convert True to port 1.
        if isinstance(value, bool):
            raise ValueError("port must be an integer, not a boolean")
        return value
