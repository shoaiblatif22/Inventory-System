"""Dependency check for the readiness probe."""

from sqlalchemy import Engine, text


def postgres_ready(database: Engine) -> bool:
    try:
        with database.connect() as connection:
            connection.execute(text("SELECT 1"))
    except Exception:  # noqa: BLE001  any failure means not ready
        return False
    return True
