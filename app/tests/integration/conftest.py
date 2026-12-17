from contextlib import suppress
from uuid import uuid4

import pika
import pytest
from pika.exceptions import AMQPError
from psycopg import sql
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url

from app.platform.shop_session import _runtime_engine
from app.tests.integration.database import connect, required_url, upgrade_head


@pytest.fixture
def cluster():
    return make_url(required_url("SCHEMA_TEST_DATABASE_URL", "a PostgreSQL 18 admin URL"))


@pytest.fixture
def empty_db(cluster, monkeypatch):
    name = f"schema_test_{uuid4().hex}"
    with connect(cluster, autocommit=True) as admin:
        assert admin.info.server_version // 10000 == 18
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        url = cluster.set(database=name)
        monkeypatch.setenv("DATABASE_URL", url.render_as_string(hide_password=False))
        try:
            yield url
        finally:
            admin.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(name)))


@pytest.fixture
def migrated_db(empty_db):
    upgrade_head()
    return empty_db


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
def shop_api(migrated_db, monkeypatch):
    """Two shops and the API pointed at the database as the inventory_api login."""
    shops = (uuid4(), uuid4())
    with connect(migrated_db) as conn:
        for shop_id in shops:
            conn.execute("INSERT INTO organisations (id, name) VALUES (%s, 'Shop')", (shop_id,))
    url = migrated_db.set(username="inventory_api", password="local-app")
    rendered = url.render_as_string(hide_password=False)
    monkeypatch.setenv("DATABASE_URL", rendered)
    monkeypatch.setenv("APP_ENV", "development")
    try:
        yield shops
    finally:
        _runtime_engine(rendered).dispose()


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
