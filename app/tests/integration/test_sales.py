"""Till sales (#37) through the API, against real PostgreSQL."""

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.__main__ import app


@pytest.fixture
def api(shop_api):
    shop_a = {"X-Organisation-ID": str(shop_api[0])}
    shop_b = {"X-Organisation-ID": str(shop_api[1])}
    with TestClient(app) as client:
        yield client, shop_a, shop_b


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
