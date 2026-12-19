from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from app import __main__ as main
from app.__main__ import app, product_service
from app.database import db as shop_session
from app.tests.fakes import InMemoryProductStore, InMemoryStockStore
from app.tests.fakes import product_service as fake_product_service


def product_payload(sku="ABC-1", **overrides):
    return {"sku": sku, "name": "Widget", "price_pence": 250, **overrides}


def product_body(sku="ABC-1", **overrides):
    return {
        "sku": sku, "name": "Widget", "quantity": 0, "price_pence": 250,
        "vat_rate": "standard", "archived": False, **overrides,
    }


@pytest.fixture
def client(monkeypatch):
    service = fake_product_service(InMemoryProductStore(), InMemoryStockStore())
    monkeypatch.setitem(app.dependency_overrides, product_service, lambda: service)
    for transaction in (shop_session.catalogue_transaction, shop_session.stock_transaction):
        monkeypatch.setitem(app.dependency_overrides, transaction, lambda: MagicMock())
    with TestClient(app) as client:
        yield client


def test_product_lifecycle_uses_shared_repository_without_dependency_override(monkeypatch):
    products, stock = InMemoryProductStore(), InMemoryStockStore()
    engine = MagicMock()
    monkeypatch.setenv("CATALOGUE_DATABASE_URL", "postgresql+psycopg://inventory_api@db/catalogue")
    monkeypatch.setenv("STOCK_DATABASE_URL", "postgresql+psycopg://inventory_api@db/stock")
    monkeypatch.setattr(shop_session, "_runtime_engine", lambda url: engine)
    monkeypatch.setattr(main, "ProductRepository", lambda connection: products)
    monkeypatch.setattr(main, "StockRepository", lambda connection: stock)
    updated = product_body(quantity=5)

    with TestClient(app) as client:
        response = client.get("/products")
        assert response.status_code == 200
        assert response.json() == []

        response = client.post("/products", json=product_payload())
        assert response.status_code == 201
        assert response.json() == product_body()

        response = client.post("/products/ABC-1/stock", json={"delta": 5})
        assert response.status_code == 200
        assert response.json() == updated

        response = client.get("/products/ABC-1")
        assert response.status_code == 200
        assert response.json() == updated

        response = client.get("/products")
        assert response.status_code == 200
        assert response.json() == [updated]


def test_create_product_returns_201_and_product(client):
    response = client.post(
        "/products", json=product_payload(quantity=5, vat_rate="reduced"),
    )

    assert response.status_code == 201
    assert response.json() == product_body(quantity=5, vat_rate="reduced")


def test_create_product_defaults_to_standard_vat_and_zero_quantity(client):
    response = client.post("/products", json=product_payload())

    assert response.status_code == 201
    assert response.json()["vat_rate"] == "standard"
    assert response.json()["quantity"] == 0


def test_create_duplicate_sku_returns_409(client):
    assert client.post("/products", json=product_payload(quantity=5)).status_code == 201

    response = client.post("/products", json=product_payload(name="Duplicate"))

    assert response.status_code == 409
    assert client.get("/products/ABC-1").json() == product_body(quantity=5)


@pytest.mark.parametrize(
    "payload",
    [
        {"name": "Widget", "price_pence": 250},
        {"sku": "ABC-1", "price_pence": 250},
        {"sku": "ABC-1", "name": "Widget"},
        product_payload(sku=""),
        product_payload(name=""),
        product_payload(vat_rate="luxury"),
        *[product_payload(price_pence=price) for price in (-1, 1.5, 1.0, "5", True, None)],
        *[product_payload(quantity=quantity) for quantity in (-1, 1.5, 1.0, "5", True, None)],
    ],
)
def test_create_product_rejects_invalid_input(client, payload):
    assert client.post("/products", json=payload).status_code == 422
    assert client.get("/products").json() == []


def test_list_products_returns_all_products_sorted_by_sku(client):
    assert client.post("/products", json=product_payload("XYZ")).status_code == 201
    assert client.post("/products", json=product_payload("ABC-1")).status_code == 201

    response = client.get("/products")

    assert response.status_code == 200
    assert [row["sku"] for row in response.json()] == ["ABC-1", "XYZ"]


def test_list_products_is_paginated(client):
    for sku in ("A", "B", "C"):
        assert client.post("/products", json=product_payload(sku)).status_code == 201

    page = client.get("/products", params={"limit": 2, "offset": 1})

    assert [row["sku"] for row in page.json()] == ["B", "C"]


@pytest.mark.parametrize("params", [{"limit": 0}, {"limit": 201}, {"offset": -1}])
def test_list_products_rejects_invalid_pagination(client, params):
    assert client.get("/products", params=params).status_code == 422


def test_list_products_filters_by_sku(client):
    for sku in ("A", "B"):
        assert client.post("/products", json=product_payload(sku)).status_code == 201

    response = client.get("/products", params={"sku": "B"})

    assert [row["sku"] for row in response.json()] == ["B"]


@pytest.mark.parametrize(("archived", "expected"), [(True, ["B"]), (False, ["A"])])
def test_list_products_filters_by_archived_status(client, archived, expected):
    assert client.post("/products", json=product_payload("A")).status_code == 201
    assert client.post("/products", json=product_payload("B", archived=True)).status_code == 201

    response = client.get("/products", params={"archived": archived})

    assert [row["sku"] for row in response.json()] == expected


def test_get_product_returns_matching_product(client):
    assert client.post("/products", json=product_payload(quantity=5)).status_code == 201

    response = client.get("/products/ABC-1")

    assert response.status_code == 200
    assert response.json() == product_body(quantity=5)


def test_get_unknown_product_returns_404(client):
    assert client.get("/products/XYZ").status_code == 404


def test_update_product_changes_only_the_given_fields(client):
    assert client.post("/products", json=product_payload(quantity=5)).status_code == 201

    response = client.patch("/products/ABC-1", json={"price_pence": 300, "vat_rate": "zero"})

    expected = product_body(quantity=5, price_pence=300, vat_rate="zero")
    assert response.status_code == 200
    assert response.json() == expected
    assert client.get("/products/ABC-1").json() == expected


def test_update_product_archives_and_unarchives(client):
    assert client.post("/products", json=product_payload()).status_code == 201

    archived = client.patch("/products/ABC-1", json={"archived": True})
    restored = client.patch("/products/ABC-1", json={"archived": False})

    assert archived.json()["archived"] is True
    assert restored.json()["archived"] is False


def test_update_unknown_product_returns_404(client):
    assert client.patch("/products/XYZ", json={"price_pence": 1}).status_code == 404


@pytest.mark.parametrize(
    "payload",
    [{"price_pence": -1}, {"price_pence": 1.5}, {"name": ""}, {"vat_rate": "luxury"},
     {"archived": "yes"}, {"quantity": 9}],
)
def test_update_product_rejects_invalid_input(client, payload):
    assert client.post("/products", json=product_payload()).status_code == 201

    assert client.patch("/products/ABC-1", json=payload).status_code == 422
    assert client.get("/products/ABC-1").json() == product_body()


@pytest.mark.parametrize(("delta", "quantity"), [(-2, 3), (2, 7)])
def test_adjust_stock_returns_updated_product(client, delta, quantity):
    assert client.post("/products", json=product_payload(quantity=5)).status_code == 201
    expected = product_body(quantity=quantity)

    response = client.post("/products/ABC-1/stock", json={"delta": delta})

    assert response.status_code == 200
    assert response.json() == expected
    assert client.get("/products/ABC-1").json() == expected


def test_adjust_stock_rejects_negative_result_without_changing_quantity(client):
    assert client.post("/products", json=product_payload(quantity=3)).status_code == 201

    response = client.post("/products/ABC-1/stock", json={"delta": -4})

    assert response.status_code == 422
    assert client.get("/products/ABC-1").json() == product_body(quantity=3)


def test_adjust_stock_for_unknown_product_returns_404(client):
    assert client.post("/products/XYZ/stock", json={"delta": 1}).status_code == 404


@pytest.mark.parametrize("payload", [{}, {"delta": 1.5}, {"delta": "1"}, {"delta": True}])
def test_adjust_stock_requires_integer_delta(client, payload):
    assert client.post("/products", json=product_payload(quantity=3)).status_code == 201

    assert client.post("/products/ABC-1/stock", json=payload).status_code == 422
    assert client.get("/products/ABC-1").json() == product_body(quantity=3)


def test_archived_products_are_hidden_from_lists_by_default(client):
    client.post("/products", json=product_payload("OLD", archived=True))
    client.post("/products", json=product_payload("NEW"))

    assert [p["sku"] for p in client.get("/products").json()] == ["NEW"]
    assert [p["sku"] for p in client.get("/products", params={"archived": True}).json()] == ["OLD"]


def test_delivery_adds_stock_as_a_receipt(client):
    assert client.post("/products", json=product_payload(quantity=5)).status_code == 201

    response = client.post("/products/ABC-1/deliveries", json={"quantity": 24})

    assert response.status_code == 200
    assert response.json() == product_body(quantity=29)
    latest = client.get("/products/ABC-1/stock-history").json()[0]
    assert (latest["kind"], latest["quantity_change"], latest["note"]) == ("receipt", 24, None)


@pytest.mark.parametrize("payload", [{"quantity": 0}, {"quantity": -3}, {"quantity": 1.5},
                                     {"quantity": "2"}, {}])
def test_delivery_rejects_zero_negative_or_non_integer_quantity(client, payload):
    assert client.post("/products", json=product_payload(quantity=5)).status_code == 201

    assert client.post("/products/ABC-1/deliveries", json=payload).status_code == 422
    assert client.get("/products/ABC-1").json() == product_body(quantity=5)
    assert len(client.get("/products/ABC-1/stock-history").json()) == 1


def test_delivery_for_unknown_product_returns_404(client):
    assert client.post("/products/XYZ/deliveries", json={"quantity": 1}).status_code == 404


def test_write_off_keeps_its_reason_as_the_note(client):
    assert client.post("/products", json=product_payload(quantity=5)).status_code == 201

    response = client.post("/products/ABC-1/stock",
                           json={"delta": -2, "reason": "  Damaged in delivery "})

    assert response.json() == product_body(quantity=3)
    latest = client.get("/products/ABC-1/stock-history").json()[0]
    assert (latest["kind"], latest["quantity_change"], latest["note"]) == (
        "adjustment", -2, "Damaged in delivery",
    )


@pytest.mark.parametrize("reason", ["", "   ", "x" * 501])
def test_adjustment_rejects_blank_or_long_reason(client, reason):
    assert client.post("/products", json=product_payload(quantity=5)).status_code == 201

    response = client.post("/products/ABC-1/stock", json={"delta": -1, "reason": reason})

    assert response.status_code == 422


def test_stock_history_is_newest_first_and_paginated(client):
    assert client.post("/products", json=product_payload(quantity=1)).status_code == 201
    for quantity in (2, 3, 4):
        client.post("/products/ABC-1/deliveries", json={"quantity": quantity})

    changes = [m["quantity_change"] for m in client.get("/products/ABC-1/stock-history").json()]
    page = client.get("/products/ABC-1/stock-history", params={"limit": 2, "offset": 1}).json()

    assert changes == [4, 3, 2, 1]
    assert [m["quantity_change"] for m in page] == [3, 2]
    assert client.get("/products/ABC-1/stock-history", params={"limit": 0}).status_code == 422


def test_stock_history_for_unknown_product_returns_404(client):
    assert client.get("/products/XYZ/stock-history").status_code == 404
