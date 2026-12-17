"""Prometheus metrics. Gauges are refreshed by the worker loop, so scrapes never touch the
broker connection, which is not thread-safe."""

from collections.abc import Iterable

from pika.adapters.blocking_connection import BlockingChannel
from prometheus_client import Counter, Gauge
from sqlalchemy import Engine, text

from app.worker.relay.broker import DEAD_LETTER

QUEUE_DEPTH = Gauge("inventory_queue_depth", "Messages ready in a RabbitMQ queue", ["queue"])
DEAD_LETTERS = Gauge("inventory_dead_letter_queue_size", "Messages in the dead-letter queue")
OUTBOX_AGE = Gauge(
    "inventory_outbox_oldest_unpublished_age_seconds",
    "How long the oldest due, unpublished outbox row has waited (0 when none)",
)
RETRIES = Counter("inventory_consumer_retries", "Messages scheduled for a retry", ["consumer"])
FAILURES = Counter(
    "inventory_consumer_dead_letters", "Messages marked failed and dead-lettered", ["consumer"],
)

_OLDEST_DUE = text("""
    SELECT COALESCE(EXTRACT(EPOCH FROM now() - min(available_at)), 0)
    FROM public.outbox WHERE published_at IS NULL AND available_at <= now()
""")


def refresh(channel: BlockingChannel, database: Engine, queues: Iterable[str]) -> None:
    for queue in queues:
        QUEUE_DEPTH.labels(queue).set(_depth(channel, queue))
    DEAD_LETTERS.set(_depth(channel, DEAD_LETTER))
    with database.connect() as connection:
        OUTBOX_AGE.set(float(connection.execute(_OLDEST_DUE).scalar_one()))


def _depth(channel: BlockingChannel, queue: str) -> int:
    return channel.queue_declare(queue, passive=True).method.message_count or 0
