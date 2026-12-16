from fastapi.testclient import TestClient

from app.main import app, get_product_repository

client = TestClient(app)


def test_health_endpoint():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_health_does_not_resolve_stock_storage(monkeypatch):
    def unavailable_repository():
        raise RuntimeError("Stock storage is unavailable")

    monkeypatch.setitem(app.dependency_overrides, get_product_repository, unavailable_repository)

    with TestClient(app) as test_client:
        response = test_client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
