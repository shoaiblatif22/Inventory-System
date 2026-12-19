"""Till sales (#37) through the API, against real PostgreSQL."""

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.__main__ import app

COLA, CASE = "5000112637922", "15000112637929"


@pytest.fixture
def api(shop_api):
    """A client and two shops. Shop A sells COLA at 90p (single and case of 12) with 7 in
    stock, and GUM at 50p (reduced VAT) with none."""
    shop_a = {"X-Organisation-ID": str(shop_api[0])}
    shop_b = {"X-Organisation-ID": str(shop_api[1])}
    with TestClient(app) as client:
        for product, barcodes in (
            ({"sku": "COLA", "name": "Cola", "price_pence": 90, "quantity": 7},
             [{"value": COLA}, {"value": CASE, "units_per_scan": 12}]),
            ({"sku": "GUM", "name": "Gum", "price_pence": 50, "vat_rate": "reduced"},
             [{"value": "5000000000002"}]),
        ):
            assert client.post("/products", headers=shop_a, json=product).status_code == 201
            for barcode in barcodes:
                assert client.post(f"/products/{product['sku']}/barcodes", headers=shop_a,
                                   json=barcode).status_code == 201
        yield client, shop_a, shop_b


def scan(client, shop, sale_id, barcode=COLA, scan_id=None):
    body = {"scan_id": str(scan_id or uuid4()), "barcode": barcode}
    return client.post(f"/sales/{sale_id}/scans", headers=shop, json=body)


def test_open_a_sale(api):
    client, shop_a, shop_b = api

    opened = client.post("/sales", headers=shop_a)
    another = client.post("/sales", headers=shop_a)  # a second till can open its own

    assert opened.status_code == 201
    assert opened.json()["status"] == "open" and opened.json()["closed_at"] is None
    assert another.status_code == 201 and another.json()["id"] != opened.json()["id"]
    sale = opened.json()["id"]
    assert client.get(f"/sales/{sale}", headers=shop_a).json() == opened.json()
    assert client.get(f"/sales/{sale}", headers=shop_b).status_code == 404
    assert client.get(f"/sales/{uuid4()}", headers=shop_a).status_code == 404
    assert client.post("/sales").status_code == 403  # no shop


def test_scan_adds_a_line_at_the_current_price_without_touching_stock(api):
    client, shop_a, _ = api
    sale = client.post("/sales", headers=shop_a).json()["id"]

    single = scan(client, shop_a, sale)
    case = scan(client, shop_a, sale, barcode=CASE)
    gum = scan(client, shop_a, sale, barcode="5000000000002")  # 0 in stock: still sold

    assert single.status_code == 200
    assert {k: v for k, v in single.json().items() if k not in ("id", "scan_id")} == {
        "sku": "COLA", "name": "Cola", "units": 1, "unit_price_pence": 90,
        "vat_rate": "standard", "line_total_pence": 90,
    }
    assert (case.json()["units"], case.json()["line_total_pence"]) == (12, 1080)
    assert (gum.status_code, gum.json()["vat_rate"]) == (200, "reduced")
    basket = client.get(f"/sales/{sale}", headers=shop_a).json()
    assert [line["sku"] for line in basket["lines"]] == ["COLA", "COLA", "GUM"]
    assert basket["total_pence"] == 90 + 1080 + 50
    assert client.get("/products/COLA", headers=shop_a).json()["quantity"] == 7  # ADR 0006


def test_a_retried_scan_adds_one_line_and_returns_the_original(api):
    client, shop_a, _ = api
    sale = client.post("/sales", headers=shop_a).json()["id"]
    scan_id = uuid4()

    original = scan(client, shop_a, sale, scan_id=scan_id)
    retried = scan(client, shop_a, sale, scan_id=scan_id)

    assert retried.status_code == 200 and retried.json() == original.json()
    assert len(client.get(f"/sales/{sale}", headers=shop_a).json()["lines"]) == 1


def test_a_later_price_change_leaves_the_line_as_charged(api):
    client, shop_a, _ = api
    sale = client.post("/sales", headers=shop_a).json()["id"]
    scan(client, shop_a, sale)

    client.patch("/products/COLA", headers=shop_a, json={"price_pence": 120, "vat_rate": "zero"})

    line = client.get(f"/sales/{sale}", headers=shop_a).json()["lines"][0]
    assert (line["unit_price_pence"], line["vat_rate"]) == (90, "standard")
    assert scan(client, shop_a, sale).json()["unit_price_pence"] == 120  # new scans: new price


def test_archived_or_unknown_products_add_no_line(api):
    client, shop_a, shop_b = api
    sale = client.post("/sales", headers=shop_a).json()["id"]
    client.patch("/products/GUM", headers=shop_a, json={"archived": True})

    archived = scan(client, shop_a, sale, barcode="5000000000002")
    unknown = scan(client, shop_a, sale, barcode="0000000000000")

    assert archived.status_code == 409 and "archived" in archived.json()["detail"]
    assert unknown.status_code == 404 and unknown.json()["detail"] == "Unknown barcode"
    assert client.get(f"/sales/{sale}", headers=shop_a).json()["lines"] == []
    assert scan(client, shop_a, uuid4()).status_code == 404
    assert scan(client, shop_b, sale).status_code == 404  # shop B has no such barcode


@pytest.mark.parametrize("body", [{}, {"scan_id": "x", "barcode": COLA},
                                  {"scan_id": str(uuid4()), "barcode": ""}])
def test_scan_body_is_validated(api, body):
    client, shop_a, _ = api
    sale = client.post("/sales", headers=shop_a).json()["id"]
    assert client.post(f"/sales/{sale}/scans", headers=shop_a, json=body).status_code == 422
