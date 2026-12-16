from unittest.mock import MagicMock, Mock
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.main import app
from app.modules.catalogue.service import Product
from app.platform.idempotency import KeyedRequest, idempotent_post

REQUEST = KeyedRequest("key", "POST", "/products", "fingerprint")


def test_reserves_key_before_work_and_stores_result_after_work():
    connection = MagicMock()
    product = Product(sku="WIDGET", name="Widget")
    result = product.model_dump()
    connection.execute.side_effect = [
        Mock(**{"scalar_one_or_none.return_value": uuid4()}),
        Mock(**{"scalar_one_or_none.return_value": REQUEST.key}),
        Mock(**{"scalar_one.return_value": result}),
    ]

    def work():
        assert connection.execute.call_count == 2
        assert "INSERT INTO public.idempotency_keys" in str(connection.execute.call_args.args[0])
        return product

    response = idempotent_post(connection, REQUEST, 201, work)

    assert response.status_code == 201
    update = connection.execute.call_args
    assert "UPDATE public.idempotency_keys" in str(update.args[0])
    assert update.args[1]["status"] == 201


@pytest.mark.parametrize("body_hash", [REQUEST.body_hash, "changed"])
def test_conflict_replays_matching_request_and_rejects_changed_body(body_hash):
    connection = MagicMock()
    stored = MagicMock()
    stored.__getitem__.return_value = (REQUEST.method, REQUEST.path, body_hash)
    stored.response_status = 201
    stored.response_body = {"sku": "WIDGET"}
    connection.execute.side_effect = [
        Mock(**{"scalar_one_or_none.return_value": uuid4()}),
        Mock(**{"scalar_one_or_none.return_value": None}),
        Mock(**{"one_or_none.return_value": stored}),
    ]
    work = Mock()

    if body_hash == REQUEST.body_hash:
        response = idempotent_post(connection, REQUEST, 201, work)
        assert response.status_code == 201
        assert response.body == b'{"sku":"WIDGET"}'
    else:
        with pytest.raises(HTTPException) as rejected:
            idempotent_post(connection, REQUEST, 201, work)
        assert rejected.value.status_code == 422
    work.assert_not_called()


@pytest.mark.parametrize("path", ["/products", "/products/{sku}/stock"])
def test_openapi_documents_optional_retry_header(path):
    operation = app.openapi()["paths"][path]["post"]
    header = next(p for p in operation["parameters"] if p["name"] == "Idempotency-Key")
    assert header["in"] == "header"
    assert not header["required"]
    assert "422" in header["description"]
