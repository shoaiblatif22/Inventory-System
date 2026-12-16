"""Correlation IDs and JSON logs, shared by the API and the worker."""

import json
import logging
from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from datetime import UTC, datetime
from uuid import UUID, uuid4

from fastapi import Request, Response

CORRELATION_HEADER = "X-Correlation-ID"
correlation_id: ContextVar[UUID | None] = ContextVar("correlation_id", default=None)
log = logging.getLogger("app.requests")


class JsonFormatter(logging.Formatter):
    """One JSON object per line, with the current correlation ID."""

    def format(self, record: logging.LogRecord) -> str:
        current = correlation_id.get()
        entry = {
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "correlation_id": str(current) if current else None,
        }
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry)


def configure_logging(level: int = logging.INFO) -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    logging.basicConfig(level=level, handlers=[handler], force=True)
    logging.getLogger("pika").setLevel(logging.WARNING)  # logs every connection step at INFO


def _incoming(value: str | None) -> UUID:
    try:
        return UUID(value) if value else uuid4()
    except ValueError:
        return uuid4()


async def correlation_middleware(
    request: Request, call_next: Callable[[Request], Awaitable[Response]],
) -> Response:
    """Use the caller's X-Correlation-ID (a UUID) or a new one for this request, log the
    request with it and return it in the response."""
    current = _incoming(request.headers.get(CORRELATION_HEADER))
    token = correlation_id.set(current)
    try:
        response = await call_next(request)
        log.info("%s %s %d", request.method, request.url.path, response.status_code)
        response.headers[CORRELATION_HEADER] = str(current)
        return response
    finally:
        correlation_id.reset(token)
