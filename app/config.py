"""API settings, read from the environment in one place."""

from typing import Literal
from uuid import UUID

from pydantic_settings import BaseSettings

Database = Literal["catalogue_database_url", "stock_database_url"]


class Settings(BaseSettings):
    """Environment variables the API and its tools use (names are case-insensitive)."""

    # Each module has its own PostgreSQL database.
    catalogue_database_url: str | None = None
    stock_database_url: str | None = None
    app_env: str = "production"
    # Development only: the shop used when a request names none, so the back office pages
    # work in a browser before sign-in exists. Ignored outside APP_ENV=development.
    dev_organisation_id: UUID | None = None
    api_host: str = "127.0.0.1"
    api_port: int = 8000
    log_level: str = "INFO"
    # OpenTelemetry (see app/telemetry.py): export only when an OTLP endpoint is set.
    otel_exporter_otlp_endpoint: str | None = None
    otel_service_name: str = "inventory-system"

    def require(self, database: Database) -> str:
        url: str | None = getattr(self, database)
        if url is None:
            raise RuntimeError(f"{database.upper()} is not set")
        return url


def load_settings() -> Settings:
    """Read the current environment. Cheap enough to call per request."""
    return Settings()
