"""Readiness against real PostgreSQL."""

from fastapi.testclient import TestClient

from app.__main__ import create_app


def test_readiness_checks_each_module_database(shop_api, monkeypatch):
    with TestClient(create_app()) as api:
        assert api.get("/ready").json() == {"catalogue": "ok", "stock": "ok"}

        monkeypatch.setenv("STOCK_DATABASE_URL", "postgresql+psycopg://nobody@127.0.0.1:1/stock")
        response = api.get("/ready")
        assert response.status_code == 503
        assert response.json() == {"catalogue": "ok", "stock": "unavailable"}
        assert api.get("/health").status_code == 200  # liveness doesn't depend on it
