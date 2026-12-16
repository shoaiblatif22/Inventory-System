from fastapi.testclient import TestClient

from app.main import app
from app.platform.health import health


def test_health_returns_ok():
    assert health() == {"status": "ok"}


def test_health_route_is_registered_and_documented():
    with TestClient(app) as client:
        response = client.get("/health")
        operation = client.get("/openapi.json").json()["paths"]["/health"]["get"]

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert operation["summary"] == "Check API liveness"
    assert "200" in operation["responses"]
