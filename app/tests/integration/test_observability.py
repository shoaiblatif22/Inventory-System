"""Correlation IDs, readiness and metrics against real PostgreSQL 18 and RabbitMQ (#14)."""

import io
import json
import logging
import os
import subprocess
from time import monotonic, sleep
from urllib.error import HTTPError
from urllib.request import urlopen
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.__main__ import create_app
from app.platform.observability import JsonFormatter
from app.platform.outbox import OutboxMessage, add_to_outbox
from app.platform.readiness import postgres_ready
from app.platform.shop_session import ShopConnection, _runtime_engine
from app.tests.integration.messaging import ProductHandler, consume, declare, row
from app.worker import metrics, probes
from app.worker.consumers.broker import parse
from app.worker.relay.broker import DEAD_LETTER, Publisher
from app.worker.relay.service import OutboxRelay


@pytest.fixture
def json_logs():
    stream, handler = io.StringIO(), logging.StreamHandler()
    handler.setStream(stream)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.addHandler(handler)
    old_level = root.level
    root.setLevel(logging.INFO)  # setLevel also clears the loggers' isEnabledFor cache
    yield lambda: [json.loads(line) for line in stream.getvalue().splitlines()]
    root.removeHandler(handler)
    root.setLevel(old_level)


def test_correlation_id_carries_from_request_to_message_to_worker(
    migrated_db, shop, worker_db, broker, monkeypatch, json_logs,
):
    api_url = migrated_db.set(username="inventory_api", password="local-app").render_as_string(
        hide_password=False)
    monkeypatch.setenv("DATABASE_URL", api_url)
    monkeypatch.setenv("APP_ENV", "development")
    handler = ProductHandler()
    channel = broker()
    Publisher(channel)
    declare(channel, handler)

    api = create_app()

    @api.post("/test-events", status_code=202)
    def create_event(connection: ShopConnection) -> None:
        add_to_outbox(connection, OutboxMessage(
            exchange="events", routing_key=handler.routing_key, payload={"sku": "COKE-330"},
        ))

    request_id = str(uuid4())
    try:
        response = TestClient(api).post("/test-events", headers={
            "X-Organisation-ID": str(shop), "X-Correlation-ID": request_id,
        })
    finally:
        _runtime_engine(api_url).dispose()  # lets the test database be dropped
    assert response.status_code == 202
    assert response.headers["X-Correlation-ID"] == request_id
    api_lines = [e for e in json_logs() if e["logger"] == "app.requests"]
    assert [(e["message"], e["correlation_id"]) for e in api_lines] == [
        ("POST /test-events 202", request_id),
    ]

    assert OutboxRelay(worker_db, Publisher(broker())).drain() == 1
    method, properties, body = channel.basic_get(handler.name, auto_ack=False)
    assert properties.correlation_id == request_id
    assert parse(properties, body).correlation_id is not None
    channel.basic_nack(method.delivery_tag, requeue=True)

    consume(channel, worker_db, handler, until=lambda: any(
        entry["logger"] == "app.worker.consumers.service" for entry in json_logs()))
    worker_lines = [e for e in json_logs() if e["logger"] == "app.worker.consumers.service"]
    assert [e["correlation_id"] for e in worker_lines] == [request_id]
    assert "done" in worker_lines[0]["message"]


def get(url):
    try:
        with urlopen(url, timeout=5) as response:
            return response.status, response.read().decode()
    except HTTPError as error:
        return error.code, error.read().decode()


def wait_for(check, timeout=60):
    deadline = monotonic() + timeout
    while not check():
        assert monotonic() < deadline, "timed out"
        sleep(1)


def test_readiness_fails_while_postgres_is_stopped(cluster, amqp_url, monkeypatch):
    container = os.environ.get("POSTGRES_TEST_CONTAINER")
    if not container:
        pytest.skip("Set POSTGRES_TEST_CONTAINER to the database's Docker container name")
    url = cluster.render_as_string(hide_password=False)
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("AMQP_URL", amqp_url)
    api = TestClient(create_app())
    database = create_engine(url, pool_pre_ping=True, connect_args={"connect_timeout": 2})
    worker = probes.serve("127.0.0.1", 0, alive=lambda: True,
                          ready=lambda: postgres_ready(database))
    worker_ready = f"http://127.0.0.1:{worker.server_address[1]}/ready"
    try:
        assert api.get("/ready").json() == {"postgres": "ok", "rabbitmq": "ok"}
        assert get(worker_ready)[0] == 200

        subprocess.run(["docker", "stop", container], check=True, capture_output=True)
        try:
            response = api.get("/ready")
            assert response.status_code == 503
            assert response.json() == {"postgres": "unavailable", "rabbitmq": "ok"}
            assert get(worker_ready)[0] == 503
            assert api.get("/health").status_code == 200  # liveness doesn't depend on it
        finally:
            subprocess.run(["docker", "start", container], check=True, capture_output=True)
        wait_for(lambda: postgres_ready(database))
        assert api.get("/ready").status_code == 200
    finally:
        worker.shutdown()
        database.dispose()


def test_metrics_report_queues_outbox_age_retries_and_dead_letters(
    worker_db, shop, broker,
):
    handler = ProductHandler()
    channel = broker()
    Publisher(channel)
    declare(channel, handler)
    publisher = Publisher(broker())
    publisher.publish(row(shop, handler))
    publisher.publish(row(shop, handler))
    with worker_db.begin() as conn:
        conn.execute(text("SELECT set_config('app.organisation_id', :s, true)"), {"s": str(shop)})
        add_to_outbox(conn, OutboxMessage(exchange="events", routing_key="nobody.listens"))
        conn.execute(text("UPDATE outbox SET available_at = now() - interval '90 seconds'"))
    dead = channel.queue_declare(DEAD_LETTER, passive=True).method.message_count

    metrics.refresh(channel, worker_db, [handler.name])
    server = probes.serve("127.0.0.1", 0, alive=lambda: True, ready=lambda: True)
    try:
        status, body = get(f"http://127.0.0.1:{server.server_address[1]}/metrics")
    finally:
        server.shutdown()

    assert status == 200
    values = {line.rsplit(" ", 1)[0]: float(line.rsplit(" ", 1)[1])
              for line in body.splitlines() if line and not line.startswith("#")}
    assert values[f'inventory_queue_depth{{queue="{handler.name}"}}'] == 2
    assert values["inventory_dead_letter_queue_size"] == dead
    assert values["inventory_outbox_oldest_unpublished_age_seconds"] >= 90
    assert "# TYPE inventory_consumer_retries_total counter" in body
    assert "# TYPE inventory_consumer_dead_letters_total counter" in body
