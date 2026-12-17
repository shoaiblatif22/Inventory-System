"""Consumer framework against real PostgreSQL 18 and RabbitMQ (issue #13)."""

from datetime import timedelta

import pytest
from sqlalchemy import text

from app.tests.integration.messaging import ProductHandler, consume, declare, products, row, scalar
from app.worker.consumers.broker import parse
from app.worker.consumers.service import (
    MAX_ATTEMPTS,
    Consumer,
    PermanentError,
    RetryableError,
)
from app.worker.relay.broker import DEAD_LETTER, Publisher
from app.worker.relay.service import OutboxRelay


@pytest.fixture
def channel(broker):
    channel = broker()
    Publisher(channel)  # declares the exchanges and dead-letter queue
    return channel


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
