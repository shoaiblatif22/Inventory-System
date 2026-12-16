"""Liveness and readiness endpoints."""

from functools import cache

from fastapi import APIRouter, Response
from sqlalchemy import Engine, create_engine

from app.config import load_settings
from app.platform.readiness import postgres_ready, rabbitmq_ready

router = APIRouter(tags=["platform"])


@cache
def _probe_engine(url: str) -> Engine:
    return create_engine(url, pool_pre_ping=True, connect_args={"connect_timeout": 2})


@router.get("/health", summary="Check API liveness")
def health() -> dict[str, str]:
    """Report that the API process is responding; no storage check is performed."""
    return {"status": "ok"}


@router.get(
    "/ready", summary="Check API readiness",
    responses={503: {"description": "PostgreSQL or RabbitMQ is unreachable"}},
)
def ready(response: Response) -> dict[str, str]:
    """Check PostgreSQL and, when `AMQP_URL` is set, RabbitMQ. Returns 503 if either fails."""
    settings = load_settings()
    checks = {"postgres": settings.database_url is not None
              and postgres_ready(_probe_engine(settings.database_url))}
    if settings.amqp_url:
        checks["rabbitmq"] = rabbitmq_ready(settings.amqp_url)
    if not all(checks.values()):
        response.status_code = 503
    return {name: "ok" if passed else "unavailable" for name, passed in checks.items()}
