"""Inbox and retry rows for consumers. Runs as the inventory_worker role."""

import json
from uuid import UUID

from sqlalchemy import Connection, text

_USE_SHOP = text("SELECT set_config('app.organisation_id', :shop, true)")
_CLAIM = text("""
    INSERT INTO public.inbox (consumer, message_id, organisation_id)
    VALUES (:consumer, :message_id, :organisation_id)
    ON CONFLICT DO NOTHING
    RETURNING message_id
""")
_SCHEDULE_RETRY = text("""
    INSERT INTO public.outbox (organisation_id, exchange, routing_key, payload, correlation_id,
                               attempt, available_at)
    VALUES (:organisation_id, '', :queue, CAST(:payload AS jsonb), :correlation_id, :attempt,
            now() + make_interval(secs => :delay))
""")


class InboxRepository:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    def use_shop(self, organisation_id: UUID) -> None:
        """Scope this transaction to the message's shop before touching shop tables."""
        self._connection.execute(_USE_SHOP, {"shop": str(organisation_id)})

    def claim(self, consumer: str, message_id: UUID, organisation_id: UUID) -> bool:
        """Record the message as processed by this consumer. False if it already was."""
        row = self._connection.execute(_CLAIM, {
            "consumer": consumer, "message_id": message_id, "organisation_id": organisation_id,
        }).first()
        return row is not None

    def schedule_retry(
        self, *, queue: str, organisation_id: UUID, payload: object,
        correlation_id: UUID | None, attempt: int, delay: float,
    ) -> None:
        """Queue the next attempt straight to the consumer's queue (default exchange), so
        other subscribers of the original event don't receive it again."""
        self._connection.execute(_SCHEDULE_RETRY, {
            "organisation_id": organisation_id, "queue": queue, "payload": json.dumps(payload),
            "correlation_id": correlation_id, "attempt": attempt, "delay": delay,
        })
