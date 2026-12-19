"""Stock takes (#32 to #35) through the API, against real PostgreSQL."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.__main__ import app
from app.modules.stock.models import StockTakeClosedError
from app.modules.stock.repository import StockRepository, StockTakeRepository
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


def add_product(client, shop, sku, quantity=0, barcode=None):
    body = {"sku": sku, "name": sku.title(), "price_pence": 100, "quantity": quantity}
    assert client.post("/products", headers=shop, json=body).status_code == 201
    if barcode:
        assert client.post(f"/products/{sku}/barcodes", headers=shop,
                           json={"value": barcode}).status_code == 201


def test_review_compares_counted_with_recorded_and_lists_the_rest(api):
    client, shop_a, _ = api
    add_product(client, shop_a, "CRISPS", quantity=4, barcode="5000000000001")
    add_product(client, shop_a, "GUM", quantity=2)
    add_product(client, shop_a, "OLD", quantity=1)
    client.patch("/products/OLD", headers=shop_a, json={"archived": True})
    take = client.post("/stock-takes", headers=shop_a).json()["id"]
    scan(client, shop_a, take, barcode="15000112637929")  # 12 COLA, recorded 7
    scan(client, shop_a, take, barcode="5000000000001")  # 1 CRISPS, recorded 4

    review = client.get(f"/stock-takes/{take}/review", headers=shop_a)

    assert review.status_code == 200
    assert review.json()["counted"] == [
        {"sku": "COLA", "name": "Cola", "counted": 12, "recorded": 7, "difference": 5},
        {"sku": "CRISPS", "name": "Crisps", "counted": 1, "recorded": 4, "difference": -3},
    ]
    assert review.json()["not_counted"] == [{"sku": "GUM", "name": "Gum", "recorded": 2}]
    assert client.get(f"/stock-takes/{uuid4()}/review", headers=shop_a).status_code == 404


def test_completion_keeps_sales_made_during_the_count(api, migrated_dbs):
    client, shop_a, _ = api
    take = client.post("/stock-takes", headers=shop_a).json()["id"]
    for _ in range(10):
        scan(client, shop_a, take)  # counted 10 (recorded 7)
    # A sale at the till after COLA was counted (the stock module records it as a sale).
    url = migrated_dbs["stock"].set(username="inventory_api", password="local-app")
    engine = create_engine(url)
    try:
        with engine.begin() as connection:
            connection.execute(text("SELECT set_config('app.organisation_id', :s, true)"),
                               {"s": shop_a["X-Organisation-ID"]})
            assert StockRepository(connection).adjust("COLA", -1, "sale") == 6
    finally:
        engine.dispose()

    completed = client.post(f"/stock-takes/{take}/complete", headers=shop_a)

    assert completed.status_code == 200
    assert completed.json()["stock_take"]["status"] == "completed"
    assert completed.json()["adjustments"] == [{"sku": "COLA", "quantity_change": 3}]
    assert client.get("/products/COLA", headers=shop_a).json()["quantity"] == 9
    latest = client.get("/products/COLA/stock-history", headers=shop_a).json()[0]
    assert (latest["kind"], latest["quantity_change"], latest["stock_take_id"]) == (
        "count", 3, take,
    )


def test_partial_count_leaves_unscanned_products_and_full_count_zeroes_them(api):
    client, shop_a, _ = api
    add_product(client, shop_a, "GUM", quantity=2)
    partial = client.post("/stock-takes", headers=shop_a).json()["id"]
    scan(client, shop_a, partial)
    assert client.post(f"/stock-takes/{partial}/complete", headers=shop_a,
                       json={"full_count": False}).status_code == 200
    assert client.get("/products/GUM", headers=shop_a).json()["quantity"] == 2
    assert client.get("/products/COLA", headers=shop_a).json()["quantity"] == 1

    full = client.post("/stock-takes", headers=shop_a).json()["id"]
    scan(client, shop_a, full)
    done = client.post(f"/stock-takes/{full}/complete", headers=shop_a,
                       json={"full_count": True}).json()

    assert done["adjustments"] == [{"sku": "GUM", "quantity_change": -2}]  # COLA unchanged
    assert client.get("/products/GUM", headers=shop_a).json()["quantity"] == 0


def test_completing_twice_returns_the_same_result_and_writes_nothing(api, migrated_dbs):
    client, shop_a, _ = api
    take = client.post("/stock-takes", headers=shop_a).json()["id"]
    scan(client, shop_a, take, barcode="15000112637929")

    first = client.post(f"/stock-takes/{take}/complete", headers=shop_a).json()
    second = client.post(f"/stock-takes/{take}/complete", headers=shop_a,
                         json={"full_count": True})

    assert second.status_code == 200 and second.json() == first
    assert first["adjustments"] == [{"sku": "COLA", "quantity_change": 5}]
    with connect(migrated_dbs["stock"]) as conn:
        assert conn.execute("SELECT count(*) FROM stock_movements WHERE kind = 'count'"
                            ).fetchone()[0] == 1
    assert scan(client, shop_a, take).status_code == 409  # completed: no more scans
    assert client.post(f"/stock-takes/{take}/cancel", headers=shop_a).status_code == 409


def test_cancelled_or_unknown_stock_take_cannot_be_completed(api):
    client, shop_a, _ = api
    take = client.post("/stock-takes", headers=shop_a).json()["id"]
    client.post(f"/stock-takes/{take}/cancel", headers=shop_a)

    assert client.post(f"/stock-takes/{take}/complete", headers=shop_a).status_code == 409
    assert client.post(f"/stock-takes/{uuid4()}/complete", headers=shop_a).status_code == 404


def test_a_sale_during_completion_is_not_lost(migrated_dbs, shop_api):
    """A sale holding the product's row makes completion wait, then completion includes it."""
    url = migrated_dbs["stock"].set(username="inventory_api", password="local-app")
    engine = create_engine(url, pool_size=3, max_overflow=0)
    shop_sql = text("SELECT set_config('app.organisation_id', :shop, true)")
    shop = str(shop_api[0])
    try:
        with engine.begin() as connection:
            connection.execute(shop_sql, {"shop": shop})
            StockRepository(connection).adjust("COLA", 10, "receipt")
            takes = StockTakeRepository(connection)
            take = takes.start().id
            takes.scan(take, uuid4(), "COLA", 10)

        sale = engine.connect()
        sale_txn = sale.begin()
        sale.execute(shop_sql, {"shop": shop})
        StockRepository(sale).adjust("COLA", -1, "sale")  # holds the row until commit

        def complete():
            with engine.begin() as connection:
                connection.execute(shop_sql, {"shop": shop})
                return StockTakeRepository(connection).complete(take, full_count=False)

        with ThreadPoolExecutor(1) as pool:
            pending = pool.submit(complete)
            with pytest.raises(TimeoutError):
                pending.result(timeout=1)  # waiting for the sale's lock
            sale_txn.commit()
            sale.close()
            completion = pending.result(timeout=30)

        assert completion.adjustments == []  # counted 10, sold 1 since: 9, already 9
        with engine.begin() as connection:
            connection.execute(shop_sql, {"shop": shop})
            assert StockRepository(connection).quantities(["COLA"]) == {"COLA": 9}
    finally:
        engine.dispose()


def test_back_office_pages_start_review_complete_and_cancel(api, monkeypatch, shop_api):
    client, shop_a, _ = api
    monkeypatch.setenv("DEV_ORGANISATION_ID", str(shop_api[0]))  # pages use the dev shop

    assert "Start or resume stock take" in client.get("/back-office/stock-takes").text
    started = client.post("/back-office/stock-takes", follow_redirects=False)
    path = started.headers["location"]
    take = path.rsplit("/", 1)[1]
    assert client.post("/back-office/stock-takes", follow_redirects=False
                       ).headers["location"] == path  # resumes the open one
    screen = client.get(path).text
    assert f'data-stock-take-id="{take}"' in screen and "stock-take.js" in screen
    scan(client, shop_a, take, barcode="15000112637929")

    review = client.get(f"{path}/review").text
    assert "COLA" in review and "+5" in review and "Complete stock take" in review
    done = client.post(f"{path}/complete", data={"full_count": "false"})
    assert done.status_code == 200 and "Stock take completed" in done.text and "+5" in done.text
    assert "stock-take.js" not in client.get(path).text  # closed: no scanning

    second = client.post("/back-office/stock-takes", follow_redirects=False).headers["location"]
    cancelled = client.post(f"{second}/cancel", follow_redirects=False)
    assert "Stock+take+cancelled" in cancelled.headers["location"]
    assert client.get(f"/back-office/stock-takes/{uuid4()}").status_code == 404
