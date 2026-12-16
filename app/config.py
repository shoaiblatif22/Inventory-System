"""API settings, read from the environment in one place."""

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Environment variables the API and its tools use (names are case-insensitive)."""

    database_url: str | None = None
    amqp_url: str | None = None  # checked by /ready when set
    app_env: str = "production"
    api_host: str = "127.0.0.1"
    api_port: int = 8000

    def require_database_url(self) -> str:
        if self.database_url is None:
            raise RuntimeError("DATABASE_URL is not set")
        return self.database_url


def load_settings() -> Settings:
    """Read the current environment. Cheap enough to call per request."""
    return Settings()
