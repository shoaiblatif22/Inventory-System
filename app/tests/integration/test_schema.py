"""Module databases, row-level security and shop sessions against real PostgreSQL."""

from uuid import uuid4

import pytest
from alembic import command
from alembic.script import ScriptDirectory
from fastapi.testclient import TestClient
from psycopg import errors

from app.__main__ import app
from app.platform.shop_session import _runtime_engine
from app.tests.integration.database import config, connect, upgrade_head

SHOP = "SELECT set_config('app.organisation_id', %s, true)"
TABLES = {
    "catalogue": {"organisations", "products", "product_identifiers", "product_imports"},
    "stock": {"stock_levels"},
}


def one(conn, statement, params=()):
    return conn.execute(statement, params).fetchone()[0]


def rls_tables(conn):
    return {row[0] for row in conn.execute("""
        SELECT relname FROM pg_class WHERE relnamespace = 'public'::regnamespace
            AND relkind = 'r' AND relrowsecurity
    """)}


def test_head_installs_each_modules_tables_in_its_own_database(migrated_dbs):
    head = ScriptDirectory.from_config(config()).get_current_head()
    for module, url in migrated_dbs.items():
        with connect(url) as conn:
            assert one(conn, "SELECT version_num FROM alembic_version") == head
            assert rls_tables(conn) == TABLES[module]
            assert not one(conn, "SELECT has_table_privilege('inventory_app', 'alembic_version', "
                                 "'UPDATE')")


def test_second_upgrade_changes_nothing(migrated_dbs):
    def snapshot():
        result = []
        for url in migrated_dbs.values():
            with connect(url) as conn:
                result.append(conn.execute("SELECT oid, xmin FROM pg_class WHERE relnamespace = "
                                           "'public'::regnamespace ORDER BY oid").fetchall())
        return result

    before = snapshot()
    upgrade_head()
    assert snapshot() == before


def test_downgrade_and_reupgrade(migrated_dbs):
    command.downgrade(config(), "base")
    for url in migrated_dbs.values():
        with connect(url) as conn:
            assert rls_tables(conn) == set()
    upgrade_head()
    for module, url in migrated_dbs.items():
        with connect(url) as conn:
            assert rls_tables(conn) == TABLES[module]


def test_app_role_sees_and_writes_only_its_shop(migrated_dbs):
    shop_a, shop_b = uuid4(), uuid4()
    with connect(migrated_dbs["catalogue"]) as conn:
        conn.execute("INSERT INTO organisations (id, name) VALUES (%s, 'A'), (%s, 'B')",
                     (shop_a, shop_b))
        conn.execute("INSERT INTO products (organisation_id, sku, name) VALUES (%s, 'X', 'X')",
                     (shop_b,))
        conn.commit()
        with conn.transaction():
            conn.execute("SET LOCAL ROLE inventory_app")
            conn.execute(SHOP, (str(shop_a),))
            assert one(conn, "SELECT count(*) FROM products") == 0
            with pytest.raises(errors.InsufficientPrivilege), conn.transaction():
                conn.execute("INSERT INTO products (organisation_id, sku, name) "
                             "VALUES (%s, 'Y', 'Y')", (shop_b,))

    with connect(migrated_dbs["stock"]) as conn, conn.transaction():
        conn.execute("SET LOCAL ROLE inventory_app")
        conn.execute(SHOP, (str(shop_a),))
        conn.execute("INSERT INTO stock_levels (sku, quantity_on_hand) VALUES ('X', 3)")
        assert one(conn, "SELECT organisation_id FROM stock_levels") == shop_a
        with pytest.raises(errors.InsufficientPrivilege), conn.transaction():
            conn.execute("INSERT INTO stock_levels (organisation_id, sku) VALUES (%s, 'Y')",
                         (shop_b,))
        with pytest.raises(errors.CheckViolation), conn.transaction():
            conn.execute("UPDATE stock_levels SET quantity_on_hand = -1")
        conn.execute(SHOP, (str(shop_b),))
        assert one(conn, "SELECT count(*) FROM stock_levels") == 0


@pytest.fixture
def client(shop_api):
    with TestClient(app) as client:
        yield client


def test_product_routes_are_scoped_to_the_shop(client, shop_api, migrated_dbs, monkeypatch):
    shop_a = {"X-Organisation-ID": str(shop_api[0])}
    shop_b = {"X-Organisation-ID": str(shop_api[1])}
    product = {
        "sku": "SHOP-A", "name": "A widget", "quantity": 0, "price_pence": 100,
        "vat_rate": "standard", "archived": False,
    }
    assert client.post("/products", headers=shop_a, json=product).status_code == 201
    assert client.post("/products", headers=shop_a, json=product).status_code == 409
    assert client.post("/products", headers=shop_b, json=product).status_code == 201
    assert client.post("/products/SHOP-A/stock", headers=shop_a, json={"delta": 5}).json() == {
        **product, "quantity": 5,
    }
    assert client.get("/products/SHOP-A", headers=shop_a).json()["quantity"] == 5
    assert client.get("/products/SHOP-A", headers=shop_b).json()["quantity"] == 0
    assert client.post("/products/NOPE/stock", headers=shop_a, json={"delta": 1}).status_code == 404
    assert client.get("/products").json() == []
    assert client.post("/products", json=product).status_code == 403
    assert client.get("/products", headers={"X-Organisation-ID": "invalid"}).status_code == 422
    monkeypatch.setenv("APP_ENV", "production")
    assert client.get("/products", headers=shop_a).json() == []

    owner = migrated_dbs["stock"].render_as_string(hide_password=False)
    monkeypatch.setenv("STOCK_DATABASE_URL", owner)
    try:
        with pytest.raises(RuntimeError, match="STOCK_DATABASE_URL must use a non-owner"):
            client.get("/products", headers=shop_a)
    finally:
        _runtime_engine(owner).dispose()


def test_new_product_with_quantity_is_stocked(client, shop_api):
    shop = {"X-Organisation-ID": str(shop_api[0])}
    body = {"sku": "COLA", "name": "Cola", "price_pence": 90, "quantity": 12}
    assert client.post("/products", headers=shop, json=body).json()["quantity"] == 12
    assert client.get("/products", headers=shop).json()[0]["quantity"] == 12
    response = client.post("/products/COLA/stock", headers=shop, json={"delta": -13})
    assert response.status_code == 422
    assert client.get("/products/COLA", headers=shop).json()["quantity"] == 12


def test_product_list_paginates_and_filters_in_postgres(client, shop_api):
    shop = {"X-Organisation-ID": str(shop_api[0])}
    for sku in ("P-1", "P-2", "P-3"):
        body = {"sku": sku, "name": "Item", "price_pence": 100}
        assert client.post("/products", headers=shop, json=body).status_code == 201
    assert client.patch("/products/P-2", headers=shop, json={"archived": True}).json()["archived"]

    def skus(**params):
        return [row["sku"] for row in client.get("/products", headers=shop, params=params).json()]

    assert skus(sku="P-1") == ["P-1"]
    assert skus(archived=True) == ["P-2"]
    assert skus(archived=False) == ["P-1", "P-3"]
    assert skus(limit=1, offset=1) == ["P-3"]


def test_deleting_a_stocked_product_archives_it_and_restore_brings_it_back(client, shop_api):
    shop = {"X-Organisation-ID": str(shop_api[0])}
    client.post("/products", headers=shop, json={"sku": "MOVED", "name": "Moved", "price_pence": 1})
    client.post("/products/MOVED/stock", headers=shop, json={"delta": 5})

    deleted = client.delete("/products/MOVED", headers=shop)
    hidden = client.get("/products", headers=shop).json()
    restored = client.patch("/products/MOVED", headers=shop, json={"archived": False})

    assert deleted.status_code == 200 and deleted.json()["archived"] is True
    assert hidden == []
    assert restored.json() == {
        "sku": "MOVED", "name": "Moved", "quantity": 5, "price_pence": 1,
        "vat_rate": "standard", "archived": False,
    }


def test_deleting_a_never_stocked_product_removes_it_and_its_barcodes(
    client, shop_api, migrated_dbs,
):
    shop = {"X-Organisation-ID": str(shop_api[0])}
    client.post("/products", headers=shop, json={"sku": "NEW", "name": "New", "price_pence": 1})
    client.post("/products/NEW/barcodes", headers=shop, json={"value": "5000112637922"})

    deleted = client.delete("/products/NEW", headers=shop)
    again = client.delete("/products/NEW", headers=shop)

    assert (deleted.status_code, again.status_code) == (204, 404)
    with connect(migrated_dbs["catalogue"]) as conn:
        assert one(conn, "SELECT count(*) FROM product_identifiers") == 0
