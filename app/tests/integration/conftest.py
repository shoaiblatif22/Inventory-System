from uuid import uuid4

import pytest
from psycopg import sql
from sqlalchemy.engine import make_url

from app.platform.shop_session import _runtime_engine
from app.tests.integration.database import connect, required_url, upgrade_head

MODULES = ("catalogue", "stock")


@pytest.fixture
def cluster():
    return make_url(required_url("SCHEMA_TEST_DATABASE_URL", "a PostgreSQL admin URL"))


@pytest.fixture
def empty_dbs(cluster, monkeypatch):
    """A new, empty database per module, with the owner URLs in the environment."""
    suffix = uuid4().hex
    urls = {module: cluster.set(database=f"{module}_test_{suffix}") for module in MODULES}
    with connect(cluster, autocommit=True) as admin:
        for module, url in urls.items():
            admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(url.database)))
            monkeypatch.setenv(
                f"{module.upper()}_DATABASE_URL", url.render_as_string(hide_password=False),
            )
        try:
            yield urls
        finally:
            for url in urls.values():
                admin.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(
                    sql.Identifier(url.database),
                ))


@pytest.fixture
def migrated_dbs(empty_dbs):
    upgrade_head()
    return empty_dbs


@pytest.fixture
def shop_api(migrated_dbs, monkeypatch):
    """Two shops and the API pointed at both databases as the inventory_api login."""
    shops = (uuid4(), uuid4())
    with connect(migrated_dbs["catalogue"]) as conn:
        for shop_id in shops:
            conn.execute("INSERT INTO organisations (id, name) VALUES (%s, 'Shop')", (shop_id,))
    rendered = []
    for module, url in migrated_dbs.items():
        api_url = url.set(username="inventory_api", password="local-app")
        rendered.append(api_url.render_as_string(hide_password=False))
        monkeypatch.setenv(f"{module.upper()}_DATABASE_URL", rendered[-1])
    monkeypatch.setenv("APP_ENV", "development")
    try:
        yield shops
    finally:
        for url in rendered:
            _runtime_engine(url).dispose()
