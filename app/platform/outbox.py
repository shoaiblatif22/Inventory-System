"""Save a message to the outbox in the caller's transaction, so it commits or rolls back
with the change that caused it. The worker's relay publishes it to RabbitMQ."""

import json
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, JsonValue
from sqlalchemy import Connection, text

from app.platform.observability import correlation_id

_INSERT = text("""
    INSERT INTO public.outbox
        (organisation_id, exchange, routing_key, payload, correlation_id, available_at)
    VALUES (NULLIF(current_setting('app.organisation_id', true), '')::uuid,
            :exchange, :routing_key, CAST(:payload AS jsonb), :correlation_id,
            COALESCE(:available_at, now()))
    RETURNING message_id
""")


class OutboxMessage(BaseModel):
    """`events` announce something that happened; `jobs` ask a worker to do something."""

    exchange: Literal["events", "jobs"]
    routing_key: str = Field(min_length=1, max_length=255)
    payload: dict[str, JsonValue] = Field(default_factory=dict)
    correlation_id: UUID | None = None
    available_at: datetime | None = None


def add_to_outbox(connection: Connection, message: OutboxMessage) -> UUID:
    """Queue the message for the current shop. Returns its message ID. Without an explicit
    correlation ID it carries the current request's."""
    row = connection.execute(_INSERT, {
        **message.model_dump(exclude={"payload"}),
        "correlation_id": message.correlation_id or correlation_id.get(),
        "payload": json.dumps(message.payload),
    })
    message_id: UUID = row.scalar_one()
    return message_id
