from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from app import main
from app.main import app, get_product_repository
from app.modules.stock.service import ProductRepository
from app.platform import shop_session


@pytest.fixture
def client(monkeypatch):
    repository = ProductRepository()
    monkeypatch.setitem(app.dependency_overrides, get_product_repository, lambda: repository)
    monkeypatch.setitem(app.dependency_overrides, shop_session.shop_transaction, lambda: MagicMock())
    with TestClient(app) as client:
        yield client


def test_product_lifecycle_uses_shared_repository_without_dependency_override(monkeypatch):
    repository = ProductRepository()
    engine = MagicMock()
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://inventory_api@postgres/inventory")
    monkeypatch.setattr(shop_session, "_runtime_engine", lambda url: engine)
    monkeypatch.setattr(main, "PostgresProductRepository", lambda connection: repository)
    product = {"sku": "ABC-1", "name": "Widget", "quantity": 0}
    updated = {**product, "quantity": 5}

    with TestClient(app) as client:
        response = client.get("/products")
        assert response.status_code == 200
        assert response.json() == []

        response = client.post("/products", json={"sku": "ABC-1", "name": "Widget"})
        assert response.status_code == 201
        assert response.json() == product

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
    product = {"sku": "ABC-1", "name": "Widget", "quantity": 5}

    response = client.post("/products", json=product)

    assert response.status_code == 201
    assert response.json() == product


def test_create_product_defaults_quantity_to_zero(client):
    response = client.post("/products", json={"sku": "ABC-1", "name": "Widget"})

    assert response.status_code == 201
    assert response.json() == {"sku": "ABC-1", "name": "Widget", "quantity": 0}


def test_create_duplicate_sku_returns_409(client):
    product = {"sku": "ABC-1", "name": "Widget", "quantity": 5}
    assert client.post("/products", json=product).status_code == 201

    response = client.post("/products", json={"sku": "ABC-1", "name": "Duplicate"})

    assert response.status_code == 409
    assert client.get("/products/ABC-1").json() == product


@pytest.mark.parametrize(
    "payload",
    [
        {"name": "Widget"},
        {"sku": "ABC-1"},
        {"sku": "", "name": "Widget"},
        {"sku": "ABC-1", "name": ""},
        *[
            {"sku": "ABC-1", "name": "Widget", "quantity": quantity}
            for quantity in (-1, 1.5, 1.0, "5", True, None)
        ],
    ],
)
def test_create_product_rejects_invalid_input(client, payload):
    assert client.post("/products", json=payload).status_code == 422
    assert client.get("/products").json() == []


def test_list_products_returns_all_products_sorted_by_sku(client):
    first = {"sku": "ABC-1", "name": "Widget", "quantity": 5}
    last = {"sku": "XYZ", "name": "Gadget", "quantity": 0}
    assert client.post("/products", json=last).status_code == 201
    assert client.post("/products", json=first).status_code == 201

    response = client.get("/products")

    assert response.status_code == 200
    assert response.json() == [first, last]


def test_get_product_returns_matching_product(client):
    product = {"sku": "ABC-1", "name": "Widget", "quantity": 5}
    assert client.post("/products", json=product).status_code == 201

    response = client.get("/products/ABC-1")

    assert response.status_code == 200
    assert response.json() == product


def test_get_unknown_product_returns_404(client):
    assert client.get("/products/XYZ").status_code == 404


@pytest.mark.parametrize(("delta", "quantity"), [(-2, 3), (2, 7)])
def test_adjust_stock_returns_updated_product(client, delta, quantity):
    product = {"sku": "ABC-1", "name": "Widget", "quantity": 5}
    assert client.post("/products", json=product).status_code == 201
    expected = {**product, "quantity": quantity}

    response = client.post("/products/ABC-1/stock", json={"delta": delta})

    assert response.status_code == 200
    assert response.json() == expected
    assert client.get("/products/ABC-1").json() == expected


def test_adjust_stock_rejects_negative_result_without_changing_quantity(client):
    product = {"sku": "ABC-1", "name": "Widget", "quantity": 3}
    assert client.post("/products", json=product).status_code == 201

    response = client.post("/products/ABC-1/stock", json={"delta": -4})

    assert response.status_code == 422
    assert client.get("/products/ABC-1").json() == product


def test_adjust_stock_for_unknown_product_returns_404(client):
    assert client.post("/products/XYZ/stock", json={"delta": 1}).status_code == 404


@pytest.mark.parametrize("payload", [{}, {"delta": 1.5}, {"delta": "1"}, {"delta": True}])
def test_adjust_stock_requires_integer_delta(client, payload):
    product = {"sku": "ABC-1", "name": "Widget", "quantity": 3}
    assert client.post("/products", json=product).status_code == 201

    assert client.post("/products/ABC-1/stock", json=payload).status_code == 422
    assert client.get("/products/ABC-1").json() == product
