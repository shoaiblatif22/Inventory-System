"""Back office pages against a real database: search, shop scoping and the development shop."""

import pytest
from fastapi.testclient import TestClient

from app.__main__ import app


@pytest.fixture
def client(shop_api):
    with TestClient(app, follow_redirects=False) as client:
        yield client


def add_product(client, shop, sku, name):
    response = client.post("/products", headers={"X-Organisation-ID": str(shop)},
                           json={"sku": sku, "name": name, "price_pence": 90})
    assert response.status_code == 201


def test_search_matches_sku_or_name_within_the_shop(client, shop_api):
    shop_a, shop_b = shop_api
    add_product(client, shop_a, "COLA-330", "Cola 330ml can")
    add_product(client, shop_a, "TEA-80", "Tea bags x80")
    add_product(client, shop_b, "COLA-OTHER", "Other shop cola")
    headers = {"X-Organisation-ID": str(shop_a)}

    by_name = client.get("/back-office/products", params={"q": "COLA"}, headers=headers).text
    by_sku = client.get("/back-office/products", params={"q": "tea-"}, headers=headers).text
    literal = client.get("/back-office/products", params={"q": "%"}, headers=headers).text

    assert "Cola 330ml can" in by_name and "Tea bags x80" not in by_name
    assert "Other shop cola" not in by_name
    assert "Tea bags x80" in by_sku and "Cola 330ml can" not in by_sku
    assert "No active products match" in literal


def test_development_shop_setting_serves_pages_without_a_header(client, shop_api, monkeypatch):
    add_product(client, shop_api[0], "COLA-330", "Cola 330ml can")
    assert "Cola 330ml can" not in client.get("/back-office/products").text

    monkeypatch.setenv("DEV_ORGANISATION_ID", str(shop_api[0]))
    assert "Cola 330ml can" in client.get("/back-office/products").text

    monkeypatch.setenv("APP_ENV", "production")
    assert "Cola 330ml can" not in client.get("/back-office/products").text


def test_stock_and_archive_forms_write_through(client, shop_api):
    add_product(client, shop_api[0], "COLA-330", "Cola 330ml can")
    headers = {"X-Organisation-ID": str(shop_api[0])}

    added = client.post("/back-office/products/COLA-330/stock", headers=headers,
                        data={"quantity": "24"})
    archived = client.post("/back-office/products/COLA-330/archive", headers=headers,
                           data={"archived": "true"})

    assert added.status_code == archived.status_code == 303
    product = client.get("/products/COLA-330", headers=headers).json()
    assert (product["quantity"], product["archived"]) == (24, True)
