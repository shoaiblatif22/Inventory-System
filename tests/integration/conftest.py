from uuid import uuid4

import pytest
from psycopg import sql
from sqlalchemy.engine import make_url

from tests.integration.database import connect, required_url, upgrade_head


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
