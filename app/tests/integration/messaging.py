"""Message helpers for integration tests against real RabbitMQ."""

from datetime import UTC, datetime
from threading import Event
from time import monotonic
from uuid import uuid4

from sqlalchemy import text

from app.worker.consumers import broker as consumers
from app.worker.consumers.service import Consumer, Message
from app.worker.relay.broker import EVENTS, declare_queue
from app.worker.relay.repository import OutboxRow


class ProductHandler:
    """Creates the product named in the message; fails as told by `errors`."""

    exchange = EVENTS

    def __init__(self, errors=()):
        self.name = self.routing_key = f"test.{uuid4().hex}"
        self.errors = list(errors)
        self.failed: list[str] = []

    def handle(self, connection, message: Message) -> None:
        if self.errors:
            raise self.errors.pop(0)
        connection.execute(text(
            "INSERT INTO products (organisation_id, sku, name, price_pence) "
            "VALUES (:shop, :sku, 'Test', 100)",
        ), {"shop": message.organisation_id, "sku": message.payload["sku"]})

    def on_failed(self, connection, message: Message, error: str) -> None:
        self.failed.append(error)


def row(shop, handler, *, attempt=1, sku="COKE-330"):
    return OutboxRow(
        id=0, message_id=uuid4(), organisation_id=shop, exchange=EVENTS,
        routing_key=handler.routing_key, payload={"sku": sku}, correlation_id=None,
        attempt=attempt, created_at=datetime.now(UTC),
    )


def declare(channel, handler):
    declare_queue(channel, handler.name, handler.exchange, handler.routing_key)


def consume(channel, worker_db, handler, *, until, settle=0.5, timeout=10):
    """Run the consumer until `until()` holds, then a little longer, then stop it.
    Returns how many messages are left in its queue."""
    tag = consumers.start(channel, Consumer(worker_db, handler), handler, Event())
    deadline = monotonic() + timeout
    while not until() and monotonic() < deadline:
        channel.connection.process_data_events(time_limit=0.2)
    channel.connection.process_data_events(time_limit=settle)
    channel.basic_cancel(tag)
    assert until(), "timed out waiting for the consumer"
    return queue_depth(channel, handler.name)


def scalar(worker_db, shop, sql, **params):
    with worker_db.begin() as conn:
        conn.execute(text("SELECT set_config('app.organisation_id', :s, true)"), {"s": str(shop)})
        return conn.execute(text(sql), params).scalar_one()


def products(worker_db, shop):
    return scalar(worker_db, shop, "SELECT count(*) FROM products")


def queue_depth(channel, queue):
    return channel.queue_declare(queue, passive=True).method.message_count
