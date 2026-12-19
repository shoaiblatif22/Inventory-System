"""Stock takes (#32, #33) through the API, against real PostgreSQL."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.__main__ import app
from app.modules.stock.models import StockTakeClosedError
from app.modules.stock.repository import StockTakeRepository
from app.tests.integration.database import connect


@pytest.fixture
def api(shop_api):
    """A client and the headers for two shops. Shop A sells COLA (single and case barcodes)."""
    shop_a = {"X-Organisation-ID": str(shop_api[0])}
    shop_b = {"X-Organisation-ID": str(shop_api[1])}
    with TestClient(app) as client:
        body = {"sku": "COLA", "name": "Cola", "price_pence": 90, "quantity": 7}
        assert client.post("/products", headers=shop_a, json=body).status_code == 201
        for barcode in ({"value": "5000112637922"},
                        {"value": "15000112637929", "units_per_scan": 12}):
            assert client.post("/products/COLA/barcodes", headers=shop_a,
                               json=barcode).status_code == 201
        yield client, shop_a, shop_b


def scan(client, shop, take_id, barcode="5000112637922", scan_id=None):
    body = {"scan_id": str(scan_id or uuid4()), "barcode": barcode}
    return client.post(f"/stock-takes/{take_id}/scans", headers=shop, json=body)


def test_start_opens_one_stock_take_per_shop(api):
    client, shop_a, shop_b = api

    started = client.post("/stock-takes", headers=shop_a)
    again = client.post("/stock-takes", headers=shop_a)
    other_shop = client.post("/stock-takes", headers=shop_b)

    assert started.status_code == 201
    assert started.json()["status"] == "open" and started.json()["counts"] == []
    assert again.status_code == 409
    assert again.json()["detail"]["open_stock_take_id"] == started.json()["id"]
    assert other_shop.status_code == 201
    assert client.post("/stock-takes").status_code == 403  # no shop


def test_cancel_keeps_counts_and_leaves_stock_alone(api, migrated_dbs):
    client, shop_a, _ = api
    take = client.post("/stock-takes", headers=shop_a).json()
    assert scan(client, shop_a, take["id"]).status_code == 200

    cancelled = client.post(f"/stock-takes/{take['id']}/cancel", headers=shop_a)

    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled" and cancelled.json()["ended_at"]
    assert cancelled.json()["counts"] == [{"sku": "COLA", "counted": 1}]
    assert client.get(f"/stock-takes/{take['id']}", headers=shop_a).json() == cancelled.json()
    assert client.get("/products/COLA", headers=shop_a).json()["quantity"] == 7
    with connect(migrated_dbs["stock"]) as conn:
        kinds = [row[0] for row in conn.execute("SELECT kind FROM stock_movements")]
    assert kinds == ["adjustment"]  # only the opening quantity: the stock take wrote none

    assert client.post(f"/stock-takes/{take['id']}/cancel", headers=shop_a).status_code == 409
    assert client.post("/stock-takes", headers=shop_a).status_code == 201  # a new one can start


def test_unknown_or_other_shops_stock_take_is_not_found(api):
    client, shop_a, shop_b = api
    take = client.post("/stock-takes", headers=shop_a).json()

    assert client.get(f"/stock-takes/{take['id']}", headers=shop_b).status_code == 404
    assert client.get(f"/stock-takes/{uuid4()}", headers=shop_a).status_code == 404
    assert client.post(f"/stock-takes/{take['id']}/cancel", headers=shop_b).status_code == 404
    assert client.get("/stock-takes/not-a-uuid", headers=shop_a).status_code == 422


def test_scans_add_units_per_scan_and_show_the_running_total(api):
    client, shop_a, _ = api
    take = client.post("/stock-takes", headers=shop_a).json()["id"]
    scan_id = uuid4()

    first = scan(client, shop_a, take, scan_id=scan_id)
    case = scan(client, shop_a, take, barcode="15000112637929")
    second = scan(client, shop_a, take)

    assert first.status_code == 200
    assert first.json() == {"scan_id": str(scan_id), "sku": "COLA", "units_added": 1, "counted": 1}
    assert (case.json()["units_added"], case.json()["counted"]) == (12, 13)
    assert second.json()["counted"] == 14
    assert client.get(f"/stock-takes/{take}", headers=shop_a).json()["counts"] == [
        {"sku": "COLA", "counted": 14},
    ]
    assert client.get("/products/COLA", headers=shop_a).json()["quantity"] == 7


def test_a_retried_scan_counts_once_and_returns_the_original_result(api):
    client, shop_a, _ = api
    take = client.post("/stock-takes", headers=shop_a).json()["id"]
    scan_id = uuid4()

    original = scan(client, shop_a, take, scan_id=scan_id)
    scan(client, shop_a, take)
    retried = scan(client, shop_a, take, scan_id=scan_id)

    assert retried.status_code == 200 and retried.json() == original.json()
    assert client.get(f"/stock-takes/{take}", headers=shop_a).json()["counts"][0]["counted"] == 2


def test_unknown_barcode_and_closed_or_unknown_stock_take(api):
    client, shop_a, shop_b = api
    take = client.post("/stock-takes", headers=shop_a).json()["id"]
    counted = scan(client, shop_a, take)

    unknown = scan(client, shop_a, take, barcode="0000000000000")
    assert unknown.status_code == 404 and unknown.json()["detail"] == "Unknown barcode"
    assert scan(client, shop_a, uuid4()).status_code == 404
    assert scan(client, shop_b, take).status_code == 404  # shop B has no such barcode

    client.post(f"/stock-takes/{take}/cancel", headers=shop_a)
    assert scan(client, shop_a, take).status_code == 409
    replay = scan(client, shop_a, take, scan_id=counted.json()["scan_id"])
    assert replay.json() == counted.json()  # a late retry of an earlier scan still succeeds


@pytest.mark.parametrize("body", [{}, {"scan_id": "x", "barcode": "1"},
                                  {"scan_id": str(uuid4()), "barcode": ""}])
def test_scan_body_is_validated(api, body):
    client, shop_a, _ = api
    take = client.post("/stock-takes", headers=shop_a).json()["id"]
    response = client.post(f"/stock-takes/{take}/scans", headers=shop_a, json=body)
    assert response.status_code == 422


def test_concurrent_retries_of_one_scan_count_once(migrated_dbs):
    url = migrated_dbs["stock"].set(username="inventory_api", password="local-app")
    engine = create_engine(url, pool_size=10, max_overflow=0)
    shop, scan_id = str(uuid4()), uuid4()
    shop_sql = text("SELECT set_config('app.organisation_id', :shop, true)")
    try:
        with engine.begin() as connection:
            connection.execute(shop_sql, {"shop": shop})
            take = StockTakeRepository(connection).start().id
        barrier = Barrier(10)

        def send(_):
            with engine.begin() as connection:
                connection.execute(shop_sql, {"shop": shop})
                barrier.wait(timeout=30)
                return StockTakeRepository(connection).scan(take, scan_id, "COLA", 12)

        with ThreadPoolExecutor(10) as pool:
            results = list(pool.map(send, range(10)))

        assert {result.counted for result in results} == {12}
        with engine.begin() as connection:
            connection.execute(shop_sql, {"shop": shop})
            store = StockTakeRepository(connection)
            assert [c.counted for c in store.get(take).counts] == [12]
            store.cancel(take)
            with pytest.raises(StockTakeClosedError):
                store.scan(take, uuid4(), "COLA", 1)
    finally:
        engine.dispose()
