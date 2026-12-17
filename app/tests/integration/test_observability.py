"""Correlation IDs and readiness against real PostgreSQL."""

import io
import json
import logging

import pytest
from fastapi.testclient import TestClient

from app.__main__ import create_app
from app.platform.observability import JsonFormatter


@pytest.fixture
def json_logs():
    stream, handler = io.StringIO(), logging.StreamHandler()
    handler.setStream(stream)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.addHandler(handler)
    old_level = root.level
    root.setLevel(logging.INFO)  # setLevel also clears the loggers' isEnabledFor cache
    yield lambda: [json.loads(line) for line in stream.getvalue().splitlines()]
    root.removeHandler(handler)
    root.setLevel(old_level)


def test_request_log_carries_the_callers_correlation_id(shop_api, json_logs):
    request_id = "6f1c1d1e-5b0a-4f43-9d55-0f8a2b2f6d11"
    with TestClient(create_app()) as api:
        response = api.post(
            "/products", json={"sku": "COLA", "name": "Cola", "price_pence": 90},
            headers={"X-Organisation-ID": str(shop_api[0]), "X-Correlation-ID": request_id},
        )

    assert response.status_code == 201
    assert response.headers["X-Correlation-ID"] == request_id
    [entry] = [e for e in json_logs() if e["logger"] == "app.requests"]
    assert entry["correlation_id"] == request_id
    assert entry["message"] == "POST /products 201"


def test_readiness_checks_each_module_database(shop_api, monkeypatch):
    with TestClient(create_app()) as api:
        assert api.get("/ready").json() == {"catalogue": "ok", "stock": "ok"}

        monkeypatch.setenv("STOCK_DATABASE_URL", "postgresql+psycopg://nobody@127.0.0.1:1/stock")
        response = api.get("/ready")
        assert response.status_code == 503
        assert response.json() == {"catalogue": "ok", "stock": "unavailable"}
        assert api.get("/health").status_code == 200  # liveness doesn't depend on it
