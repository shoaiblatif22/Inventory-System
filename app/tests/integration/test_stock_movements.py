"""The stock module as the single writer of stock (#27), against real PostgreSQL."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from psycopg import errors
from sqlalchemy import create_engine, text

from app.__main__ import app
from app.modules.stock.repository import StockRepository
from app.tests.integration.database import connect

SALES = 50
SHOP = text("SELECT set_config('app.organisation_id', :shop, true)")


@pytest.fixture
def stock_engine(migrated_dbs):
    """Parallel connections to the stock database as the API's non-owner login."""
    url = migrated_dbs["stock"].set(username="inventory_api", password="local-app")
    engine = create_engine(url, pool_size=SALES, max_overflow=0)
    yield engine
    engine.dispose()


def sell_one(engine, shop, barrier):
    with engine.begin() as connection:
        connection.execute(SHOP, {"shop": str(shop)})
        barrier.wait(timeout=30)  # start every sale's transaction at the same moment
        return StockRepository(connection).adjust("COLA", -1, "sale")


def test_concurrent_sales_lose_no_updates(stock_engine):
    shop = uuid4()
    with stock_engine.begin() as connection:
        connection.execute(SHOP, {"shop": str(shop)})
        assert StockRepository(connection).adjust("COLA", 80, "receipt") == 80

    barrier = Barrier(SALES)
    with ThreadPoolExecutor(SALES) as pool:
        results = list(pool.map(lambda _: sell_one(stock_engine, shop, barrier), range(SALES)))

    assert sorted(results) == list(range(30, 80))
    with stock_engine.begin() as connection:
        connection.execute(SHOP, {"shop": str(shop)})
        assert StockRepository(connection).quantities(["COLA"]) == {"COLA": 30}
        movements = connection.execute(text(
            "SELECT kind, count(*), sum(quantity_change) FROM stock_movements GROUP BY kind "
            "ORDER BY kind"
        )).all()
    assert movements == [("receipt", 1, 80), ("sale", SALES, -SALES)]


def test_refused_sale_writes_nothing(stock_engine):
    shop = uuid4()
    with stock_engine.begin() as connection:
        connection.execute(SHOP, {"shop": str(shop)})
        store = StockRepository(connection)
        store.adjust("COLA", 1, "receipt")
        assert store.adjust("COLA", -2, "sale") is None
        assert store.adjust("NEW", -1, "sale") is None
        count = connection.execute(text("SELECT count(*) FROM stock_movements")).scalar_one()
    assert count == 1


def test_movements_are_append_only_and_scoped_to_the_shop(migrated_dbs):
    shop_a, shop_b = uuid4(), uuid4()
    with connect(migrated_dbs["stock"]) as conn, conn.transaction():
        conn.execute("SET LOCAL ROLE inventory_app")
        conn.execute("SELECT set_config('app.organisation_id', %s, true)", (str(shop_a),))
        conn.execute("INSERT INTO stock_levels (sku, quantity_on_hand) VALUES ('X', 3)")
        conn.execute("INSERT INTO stock_movements (sku, kind, quantity_change) "
                     "VALUES ('X', 'receipt', 3)")
        for statement in ("UPDATE stock_movements SET quantity_change = 4",
                          "DELETE FROM stock_movements"):
            with pytest.raises(errors.InsufficientPrivilege), conn.transaction():
                conn.execute(statement)
        with pytest.raises(errors.CheckViolation), conn.transaction():
            conn.execute("INSERT INTO stock_movements (sku, kind, quantity_change) "
                         "VALUES ('X', 'theft', 1)")
        with pytest.raises(errors.ForeignKeyViolation), conn.transaction():
            conn.execute("INSERT INTO stock_movements (sku, kind, quantity_change) "
                         "VALUES ('UNSTOCKED', 'sale', -1)")
        conn.execute("SELECT set_config('app.organisation_id', %s, true)", (str(shop_b),))
        assert conn.execute("SELECT count(*) FROM stock_movements").fetchone()[0] == 0


def test_api_stock_changes_are_recorded_as_movements(shop_api, migrated_dbs):
    shop = {"X-Organisation-ID": str(shop_api[0])}
    with TestClient(app) as client:
        body = {"sku": "COLA", "name": "Cola", "price_pence": 90, "quantity": 12}
        assert client.post("/products", headers=shop, json=body).status_code == 201
        assert client.post("/products/COLA/stock", headers=shop, json={"delta": -2}).json()[
            "quantity"] == 10
        assert client.post("/products/COLA/stock", headers=shop,
                           json={"delta": -11}).status_code == 422

    with connect(migrated_dbs["stock"]) as conn:
        rows = conn.execute("SELECT organisation_id, sku, kind, quantity_change "
                            "FROM stock_movements ORDER BY id").fetchall()
    assert rows == [(shop_api[0], "COLA", "adjustment", 12), (shop_api[0], "COLA", "adjustment", -2)]
