"""Worker settings, read from the environment in one place."""

from pydantic_settings import BaseSettings


class WorkerSettings(BaseSettings):
    """Environment variables the worker needs (names are case-insensitive)."""

    database_url: str
    amqp_url: str
    probe_host: str = "127.0.0.1"  # /health, /ready and /metrics
    probe_port: int = 8001


def load_settings() -> WorkerSettings:
    return WorkerSettings()  # type: ignore[call-arg]  # values come from the environment
