"""Outbox relay against real PostgreSQL 18 and RabbitMQ (issue #12)."""

import os
import subprocess
from contextlib import suppress
from threading import Event, Thread
from time import monotonic, sleep
from uuid import UUID, uuid4

import pika
import pytest
from pika.exceptions import AMQPError
from sqlalchemy import create_engine, text

from app.platform.outbox import OutboxMessage, add_to_outbox
from tests.integration.database import connect, required_url
from worker.relay.broker import EVENTS, Publisher, declare_queue
from worker.relay.repository import OutboxRow
from worker.relay.service import OutboxRelay


@pytest.fixture
def amqp_url():
    return required_url("RABBITMQ_TEST_URL", "a RabbitMQ URL, e.g. amqp://app:app@localhost:5672/")


@pytest.fixture
def shop(migrated_db):
    shop_id = uuid4()
    with connect(migrated_db) as conn:
        conn.execute("INSERT INTO organisations (id, name) VALUES (%s, 'Shop')", (shop_id,))
    return shop_id


@pytest.fixture
def app_db(migrated_db):
    engine = create_engine(migrated_db.set(username="inventory_api", password="local-app"))
    yield engine
    engine.dispose()


@pytest.fixture
def worker_db(migrated_db):
    engine = create_engine(
        migrated_db.set(username="inventory_worker_login", password="local-worker")
    )
    yield engine
    engine.dispose()


@pytest.fixture
def broker(amqp_url):
    connections = []

    def open_channel():
        connection = pika.BlockingConnection(pika.URLParameters(amqp_url))
        connections.append(connection)
        return connection.channel()

    yield open_channel
    for connection in connections:
        with suppress(AMQPError):  # connections from before a broker restart are dead
            connection.close()


@pytest.fixture
def queue(broker):
    """A quorum queue bound to this test's routing key on the events exchange."""
    name, channel = f"test.{uuid4().hex}", broker()
    Publisher(channel)  # declares the exchanges
    declare_queue(channel, name, EVENTS, name)
    yield name
    broker().queue_delete(name)  # a new channel: the broker may have restarted


def received(broker, queue) -> list[UUID]:
    channel, ids = broker(), []
    while (message := channel.basic_get(queue, auto_ack=True))[0] is not None:
        ids.append(UUID(message[1].message_id))
    return ids


def save(app_db, shop, queue, *, rollback=False, **fields) -> UUID:
    with app_db.connect() as conn, conn.begin() as transaction:
        conn.execute(text("SELECT set_config('app.organisation_id', :s, true)"), {"s": str(shop)})
        message_id = add_to_outbox(conn, OutboxMessage(
            exchange="events", routing_key=queue, payload={"sku": "COKE-330"}, **fields,
        ))
        if rollback:
            transaction.rollback()
    return message_id


def outbox(worker_db, message_id):
    with worker_db.connect() as conn:
        return conn.execute(
            text("SELECT published_at, publish_attempts FROM outbox WHERE message_id = :m"),
            {"m": message_id},
        ).one()


def test_rolled_back_outbox_write_publishes_nothing(app_db, worker_db, shop, broker, queue):
    save(app_db, shop, queue, rollback=True)
    committed = save(app_db, shop, queue)

    assert OutboxRelay(worker_db, Publisher(broker())).drain() == 1
    assert received(broker, queue) == [committed]
    published_at, attempts = outbox(worker_db, committed)
    assert published_at is not None and attempts == 1


def test_two_relays_at_once_publish_each_row_once(app_db, worker_db, shop, broker, queue):
    saved = [save(app_db, shop, queue) for _ in range(4)]
    first_claimed, second_done = Event(), Event()

    class HoldingPublisher(Publisher):
        """Holds its claimed rows locked until the other relay has finished."""

        def publish(self, row: OutboxRow) -> None:
            first_claimed.set()
            assert second_done.wait(10)
            super().publish(row)

    first = OutboxRelay(worker_db, HoldingPublisher(broker()))
    result: list[int] = []
    thread = Thread(target=lambda: result.append(first.relay_once(limit=2)))
    thread.start()
    assert first_claimed.wait(10)
    second_count = OutboxRelay(worker_db, Publisher(broker())).drain()
    second_done.set()
    thread.join(10)

    assert (result, second_count) == ([2], 2)
    assert sorted(received(broker, queue)) == sorted(saved)


def test_rows_wait_while_the_broker_is_down(app_db, worker_db, shop, broker, queue):
    container = os.environ.get("RABBITMQ_TEST_CONTAINER")
    if not container:
        pytest.skip("Set RABBITMQ_TEST_CONTAINER to the broker's Docker container name")
    relay = OutboxRelay(worker_db, Publisher(broker()))
    message_id = save(app_db, shop, queue)

    subprocess.run(["docker", "stop", container], check=True, capture_output=True)
    try:
        with pytest.raises(AMQPError):
            relay.relay_once()
        assert outbox(worker_db, message_id) == (None, 1)
    finally:
        subprocess.run(["docker", "start", container], check=True, capture_output=True)

    deadline = monotonic() + 90
    while True:
        try:
            channel = broker()
            break
        except AMQPError:
            if monotonic() > deadline:
                raise
            sleep(1)
    assert OutboxRelay(worker_db, Publisher(channel)).drain() == 1
    assert received(broker, queue) == [message_id]
    assert outbox(worker_db, message_id)[1] == 2


def test_delayed_row_waits_until_available(app_db, worker_db, shop, broker, queue):
    with app_db.connect() as conn:
        later = conn.execute(text("SELECT now() + interval '10 minutes'")).scalar_one()
    message_id = save(app_db, shop, queue, available_at=later)
    relay = OutboxRelay(worker_db, Publisher(broker()))

    assert relay.drain() == 0
    assert received(broker, queue) == []

    with worker_db.begin() as conn:
        conn.execute(text("UPDATE outbox SET available_at = now() WHERE message_id = :m"),
                     {"m": message_id})
    assert relay.drain() == 1
    assert received(broker, queue) == [message_id]
