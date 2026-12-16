from fastapi.testclient import TestClient

from app.main import app, get_product_repository

client = TestClient(app)


def test_health_endpoint():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_health_response_matches_public_openapi_schema():
    with TestClient(app) as test_client:
        openapi = test_client.get("/openapi.json")
        health = test_client.get("/health")

    assert openapi.status_code == 200
    assert health.status_code == 200
    operation = openapi.json()["paths"]["/health"]["get"]
    assert "platform" in operation["tags"]
    content_type = health.headers["content-type"].split(";", 1)[0]
    schema = operation["responses"]["200"]["content"][content_type]["schema"]
    assert schema["type"] == "object"
    assert schema["additionalProperties"]["type"] == "string"
    assert health.json() == {"status": "ok"}


def test_health_does_not_resolve_stock_storage(monkeypatch):
    def unavailable_repository():
        raise RuntimeError("Stock storage is unavailable")

    monkeypatch.setitem(app.dependency_overrides, get_product_repository, unavailable_repository)

    with TestClient(app) as test_client:
        response = test_client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
