"""Relay committed outbox rows to RabbitMQ, at least once and in order of availability."""

from typing import Protocol

from pika.exceptions import AMQPError
from sqlalchemy import Engine

from app.worker.relay.repository import OutboxRepository, OutboxRow

BATCH_SIZE = 100


class MessagePublisher(Protocol):
    def publish(self, row: OutboxRow) -> None: ...


class OutboxRelay:
    """Each batch holds `FOR UPDATE SKIP LOCKED` locks while it publishes, so concurrent
    relays never send the same row. A row is marked published only after the broker confirms
    it. If the commit then fails the row is sent again: consumers deduplicate by message ID."""

    def __init__(self, database: Engine, publisher: MessagePublisher) -> None:
        self._database = database
        self._publisher = publisher

    def relay_once(self, limit: int = BATCH_SIZE) -> int:
        """Publish up to `limit` due rows and return how many were published. Raises the
        broker error after recording it, leaving unsent rows for the next run."""
        failure: AMQPError | None = None
        with self._database.begin() as connection:
            outbox = OutboxRepository(connection)
            rows = outbox.claim_due(limit)
            published: list[int] = []
            for row in rows:
                try:
                    self._publisher.publish(row)
                except AMQPError as exc:
                    failure = exc
                    break
                published.append(row.id)
            outbox.mark_published(published)
            if failure is not None:
                outbox.record_failure([rows[len(published)].id])
        if failure is not None:
            raise failure
        return len(published)

    def drain(self) -> int:
        """Publish every due row, one batch at a time."""
        total = 0
        while (sent := self.relay_once()) == BATCH_SIZE:
            total += sent
        return total + sent
