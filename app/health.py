"""Liveness and readiness endpoints."""

from functools import cache

from fastapi import APIRouter, Response
from sqlalchemy import Engine, create_engine, text

from app.config import load_settings

router = APIRouter(tags=["health"])


@cache
def _probe_engine(url: str) -> Engine:
    return create_engine(url, pool_pre_ping=True, connect_args={"connect_timeout": 2})


def postgres_ready(database: Engine) -> bool:
    try:
        with database.connect() as connection:
            connection.execute(text("SELECT 1"))
    except Exception:  # noqa: BLE001  any failure means not ready
        return False
    return True


@router.get("/health", summary="Check API liveness")
def health() -> dict[str, str]:
    """Report that the API process is responding; no storage check is performed."""
    return {"status": "ok"}


@router.get(
    "/ready", summary="Check API readiness",
    responses={503: {"description": "A module database is unreachable"}},
)
def ready(response: Response) -> dict[str, str]:
    """Check each module's PostgreSQL database. Returns 503 if any fails."""
    settings = load_settings()
    urls = {"catalogue": settings.catalogue_database_url, "stock": settings.stock_database_url}
    checks = {name: url is not None and postgres_ready(_probe_engine(url))
              for name, url in urls.items()}
    if not all(checks.values()):
        response.status_code = 503
    return {name: "ok" if passed else "unavailable" for name, passed in checks.items()}
