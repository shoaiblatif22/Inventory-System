"""RabbitMQ topology and confirmed publishing."""

import json
from typing import Any

import pika
from pika.adapters.blocking_connection import BlockingChannel

from app.worker.relay.repository import OutboxRow

EVENTS = "events"  # topic exchange: publish/subscribe
JOBS = "jobs"  # direct exchange: one work queue per job type
DEAD_LETTER = "dead-letter"


def declare_topology(channel: BlockingChannel) -> None:
    """Declare the exchanges and the dead-letter queue. Safe to repeat."""
    channel.exchange_declare(EVENTS, exchange_type="topic", durable=True)
    channel.exchange_declare(JOBS, exchange_type="direct", durable=True)
    channel.exchange_declare(DEAD_LETTER, exchange_type="fanout", durable=True)
    channel.queue_declare(DEAD_LETTER, durable=True, arguments={"x-queue-type": "quorum"})
    channel.queue_bind(DEAD_LETTER, DEAD_LETTER)


def declare_queue(channel: BlockingChannel, queue: str, exchange: str, routing_key: str) -> None:
    """Declare a consumer's quorum queue. Messages it rejects for good, or that exceed
    RabbitMQ's delivery limit (20 by default), go to the dead-letter queue."""
    arguments: dict[str, Any] = {"x-queue-type": "quorum", "x-dead-letter-exchange": DEAD_LETTER}
    channel.queue_declare(queue, durable=True, arguments=arguments)
    channel.queue_bind(queue, exchange, routing_key=routing_key)


class Publisher:
    """Publishes with publisher confirms: `publish` returns only once the broker has the
    message, and raises a pika AMQPError if it was refused or the connection failed."""

    def __init__(self, channel: BlockingChannel) -> None:
        declare_topology(channel)
        channel.confirm_delivery()
        self._channel = channel

    def publish(self, row: OutboxRow) -> None:
        properties = pika.BasicProperties(
            content_type="application/json",
            delivery_mode=pika.DeliveryMode.Persistent,
            message_id=str(row.message_id),
            correlation_id=str(row.correlation_id) if row.correlation_id else None,
            timestamp=int(row.created_at.timestamp()),
            headers={"organisation_id": str(row.organisation_id), "x-attempt": row.attempt},
        )
        body = json.dumps(row.payload)
        self._channel.basic_publish(row.exchange, row.routing_key, body, properties)
