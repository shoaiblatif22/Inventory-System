"""Barcodes against a real database: per-shop uniqueness, conflicts and scanner lookup."""

import pytest
from fastapi.testclient import TestClient

from app.__main__ import app


@pytest.fixture
def client(shop_api):
    with TestClient(app) as client:
        yield client


@pytest.fixture
def shop_a(shop_api):
    return {"X-Organisation-ID": str(shop_api[0])}


@pytest.fixture
def shop_b(shop_api):
    return {"X-Organisation-ID": str(shop_api[1])}


def add_product(client, shop, sku, name="Cola 330ml can"):
    response = client.post("/products", headers=shop, json={"sku": sku, "name": name, "price_pence": 90})
    assert response.status_code == 201


def test_added_barcode_is_listed_and_found_by_scanner(client, shop_a):
    add_product(client, shop_a, "COLA")

    added = client.post("/products/COLA/barcodes", headers=shop_a, json={"value": "5000112637922"})
    listed = client.get("/products/COLA/barcodes", headers=shop_a)
    scanned = client.get("/products/by-barcode/5000112637922", headers=shop_a)

    assert added.status_code == 201
    assert added.json() == {"value": "5000112637922", "kind": "gtin", "units_per_scan": 1}
    assert listed.json() == [added.json()]
    assert scanned.status_code == 200
    assert scanned.json()["units_per_scan"] == 1
    assert scanned.json()["product"]["sku"] == "COLA"


def test_case_barcode_scans_as_twelve_units(client, shop_a):
    add_product(client, shop_a, "COLA")
    case = {"value": "15000112637929", "kind": "supplier", "units_per_scan": 12}

    assert client.post("/products/COLA/barcodes", headers=shop_a, json=case).status_code == 201
    scanned = client.get("/products/by-barcode/15000112637929", headers=shop_a)

    assert scanned.json()["units_per_scan"] == 12


def test_barcode_on_another_product_is_rejected_with_its_name(client, shop_a):
    add_product(client, shop_a, "COLA", name="Cola 330ml can")
    add_product(client, shop_a, "LEMON", name="Lemonade 330ml can")
    client.post("/products/COLA/barcodes", headers=shop_a, json={"value": "123"})

    clash = client.post("/products/LEMON/barcodes", headers=shop_a, json={"value": "123"})

    assert clash.status_code == 409
    assert clash.json()["detail"] == {"message": "Barcode already in use", "product_name": "Cola 330ml can"}


def test_same_barcode_can_be_used_in_another_shop(client, shop_a, shop_b):
    add_product(client, shop_a, "COLA")
    add_product(client, shop_b, "COLA")

    first = client.post("/products/COLA/barcodes", headers=shop_a, json={"value": "123"})
    second = client.post("/products/COLA/barcodes", headers=shop_b, json={"value": "123"})

    assert (first.status_code, second.status_code) == (201, 201)


def test_barcode_from_another_shop_is_not_found(client, shop_a, shop_b):
    add_product(client, shop_a, "COLA")
    client.post("/products/COLA/barcodes", headers=shop_a, json={"value": "123"})

    assert client.get("/products/by-barcode/123", headers=shop_b).status_code == 404


def test_removed_barcode_is_unknown_to_scanner(client, shop_a):
    add_product(client, shop_a, "COLA")
    client.post("/products/COLA/barcodes", headers=shop_a, json={"value": "123"})

    removed = client.delete("/products/COLA/barcodes/123", headers=shop_a)
    again = client.delete("/products/COLA/barcodes/123", headers=shop_a)
    scanned = client.get("/products/by-barcode/123", headers=shop_a)

    assert (removed.status_code, again.status_code) == (204, 404)
    assert scanned.status_code == 404
    assert scanned.json()["detail"] == "Unknown barcode"


def test_barcode_for_unknown_product_is_404(client, shop_a):
    response = client.post("/products/NOPE/barcodes", headers=shop_a, json={"value": "123"})

    assert response.status_code == 404


@pytest.mark.parametrize("units", [0, -1, "12"])
def test_units_per_scan_must_be_a_positive_whole_number(client, shop_a, units):
    add_product(client, shop_a, "COLA")

    response = client.post(
        "/products/COLA/barcodes", headers=shop_a, json={"value": "123", "units_per_scan": units},
    )

    assert response.status_code == 422
