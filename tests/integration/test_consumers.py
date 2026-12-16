"""Consumer framework against real PostgreSQL 18 and RabbitMQ (issue #13)."""

from datetime import UTC, datetime, timedelta
from threading import Event
from time import monotonic
from uuid import uuid4

import pytest
from sqlalchemy import text

from worker.consumers import broker as consumers
from worker.consumers.broker import parse
from worker.consumers.service import (
    MAX_ATTEMPTS,
    Consumer,
    Message,
    PermanentError,
    RetryableError,
)
from worker.relay.broker import DEAD_LETTER, EVENTS, Publisher, declare_queue
from worker.relay.repository import OutboxRow
from worker.relay.service import OutboxRelay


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


@pytest.fixture
def channel(broker):
    channel = broker()
    Publisher(channel)  # declares the exchanges and dead-letter queue
    return channel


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


def test_duplicate_delivery_takes_effect_once(broker, channel, worker_db, shop):
    handler = ProductHandler()
    declare(channel, handler)
    message = row(shop, handler)
    publisher = Publisher(broker())
    publisher.publish(message)
    publisher.publish(message)

    assert consume(channel, worker_db, handler, until=lambda: products(worker_db, shop) == 1) == 0
    assert products(worker_db, shop) == 1
    assert scalar(worker_db, shop, "SELECT count(*) FROM inbox WHERE message_id = :m",
                  m=message.message_id) == 1


def test_crash_before_acknowledgement_is_redelivered_but_takes_effect_once(
    broker, channel, worker_db, shop,
):
    handler = ProductHandler()
    declare(channel, handler)
    Publisher(broker()).publish(row(shop, handler))

    crashing = broker()
    _, properties, body = crashing.basic_get(handler.name, auto_ack=False)
    Consumer(worker_db, handler).process(parse(properties, body))  # commits
    crashing.connection.close()  # dies before the ack: RabbitMQ requeues the message

    assert consume(channel, worker_db, handler, until=lambda: scalar(
        worker_db, shop, "SELECT count(*) FROM inbox") == 1) == 0
    assert products(worker_db, shop) == 1


def test_retry_is_a_delayed_outbox_row_to_the_same_consumer(broker, channel, worker_db, shop):
    handler = ProductHandler([RetryableError("HTTP 429", retry_after=30)])
    first = row(shop, handler)
    declare(channel, handler)
    Publisher(broker()).publish(first)
    consume(channel, worker_db, handler, until=lambda: scalar(
        worker_db, shop, "SELECT count(*) FROM outbox WHERE routing_key = :q", q=handler.name,
    ) == 1)

    with worker_db.begin() as conn:
        retry = conn.execute(text(
            "SELECT exchange, attempt, available_at - created_at AS delay, payload "
            "FROM outbox WHERE routing_key = :q"), {"q": handler.name}).one()
        assert (retry.exchange, retry.attempt, retry.payload) == ("", 2, {"sku": "COKE-330"})
        assert timedelta(seconds=30) <= retry.delay < timedelta(seconds=31)
        assert products(worker_db, shop) == 0
        conn.execute(text("UPDATE outbox SET available_at = now() WHERE routing_key = :q"),
                     {"q": handler.name})

    assert OutboxRelay(worker_db, Publisher(broker())).drain() == 1
    consume(channel, worker_db, handler, until=lambda: products(worker_db, shop) == 1)
    assert handler.failed == []


@pytest.mark.parametrize(("error", "attempt"), [
    (PermanentError("HTTP 400 Bad Request"), 1),
    (RetryableError("HTTP 503"), MAX_ATTEMPTS),
])
def test_poison_message_is_marked_failed_and_dead_lettered(
    broker, channel, worker_db, shop, error, attempt,
):
    handler = ProductHandler([error])
    message = row(shop, handler, attempt=attempt)
    declare(channel, handler)
    Publisher(broker()).publish(message)

    consume(channel, worker_db, handler, until=lambda: handler.failed == [str(error)])

    dead = broker()
    letters = []
    while (got := dead.basic_get(DEAD_LETTER, auto_ack=False))[0] is not None:
        letters.append(got[1].message_id)
        if got[1].message_id == str(message.message_id):
            dead.basic_ack(got[0].delivery_tag)
    dead.connection.close()  # returns other tests' dead letters unacked
    assert str(message.message_id) in letters
    assert scalar(worker_db, shop, "SELECT count(*) FROM outbox") == 0  # no retry scheduled
