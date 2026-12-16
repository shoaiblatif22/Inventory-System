"""Dependency checks for readiness probes, shared by the API and the worker."""

import pika
from sqlalchemy import Engine, text


def postgres_ready(database: Engine) -> bool:
    try:
        with database.connect() as connection:
            connection.execute(text("SELECT 1"))
    except Exception:  # noqa: BLE001  any failure means not ready
        return False
    return True


def rabbitmq_ready(url: str) -> bool:
    parameters = pika.URLParameters(url)
    parameters.socket_timeout = parameters.blocked_connection_timeout = 2
    parameters.connection_attempts = 1
    try:
        pika.BlockingConnection(parameters).close()
    except Exception:  # noqa: BLE001
        return False
    return True
