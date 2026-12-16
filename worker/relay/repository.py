"""Outbox rows the relay claims and marks. Runs as the inventory_worker role."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, JsonValue
from sqlalchemy import Connection, text

_CLAIM_DUE = text("""
    SELECT id, message_id, organisation_id, exchange, routing_key, payload, correlation_id,
           attempt, created_at
    FROM public.outbox
    WHERE published_at IS NULL AND available_at <= now()
    ORDER BY available_at, id
    LIMIT :limit
    FOR UPDATE SKIP LOCKED
""")
_MARK_PUBLISHED = text("""
    UPDATE public.outbox SET published_at = now(), publish_attempts = publish_attempts + 1
    WHERE id = ANY(:ids)
""")
_RECORD_FAILURE = text(
    "UPDATE public.outbox SET publish_attempts = publish_attempts + 1 WHERE id = ANY(:ids)"
)


class OutboxRow(BaseModel):
    id: int
    message_id: UUID
    organisation_id: UUID
    exchange: str
    routing_key: str
    payload: JsonValue
    correlation_id: UUID | None
    attempt: int
    created_at: datetime


class OutboxRepository:
    """Row locks last until the caller's transaction ends, so no other relay sees the rows."""

    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    def claim_due(self, limit: int) -> list[OutboxRow]:
        rows = self._connection.execute(_CLAIM_DUE, {"limit": limit}).mappings()
        return [OutboxRow.model_validate(dict(row)) for row in rows]

    def mark_published(self, ids: list[int]) -> None:
        if ids:
            self._connection.execute(_MARK_PUBLISHED, {"ids": ids})

    def record_failure(self, ids: list[int]) -> None:
        if ids:
            self._connection.execute(_RECORD_FAILURE, {"ids": ids})
