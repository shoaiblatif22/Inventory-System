from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from fastapi import HTTPException, Request

from app.__main__ import app
from app.database import db as shop_session


def test_verified_shop_takes_precedence_over_development_header(monkeypatch):
    monkeypatch.setenv("APP_ENV", "development")
    request = Request({"type": "http"})
    request.state.organisation_id = uuid4()
    assert shop_session._request_shop(request, "not a UUID") == request.state.organisation_id


def test_development_header_is_opt_in_and_validated(monkeypatch):
    request = Request({"type": "http"})
    shop = uuid4()
    monkeypatch.delenv("APP_ENV", raising=False)
    assert shop_session._request_shop(request, str(shop)) is None
    monkeypatch.setenv("APP_ENV", "development")
    assert shop_session._request_shop(request, str(shop)) == shop
    assert shop_session._request_shop(request) is None
    with pytest.raises(HTTPException) as error:
        shop_session._request_shop(request, "not a UUID")
    assert error.value.status_code == 422


@pytest.mark.parametrize("shop", [uuid4(), None])
@pytest.mark.parametrize("valid_role", [True, False])
@pytest.mark.parametrize(("transaction_for", "variable"), [
    (shop_session.catalogue_transaction, "CATALOGUE_DATABASE_URL"),
    (shop_session.stock_transaction, "STOCK_DATABASE_URL"),
])
def test_transaction_sets_local_shop_and_checks_login_before_yielding(
    monkeypatch, shop, valid_role, transaction_for, variable,
):
    engine = MagicMock()
    connection = engine.begin.return_value.__enter__.return_value
    connection.execute.return_value.scalar_one.return_value = valid_role
    urls = []
    monkeypatch.setattr(shop_session, "_runtime_engine", lambda url: urls.append(url) or engine)
    monkeypatch.setenv(variable, f"postgresql+psycopg://inventory_api@db/{variable}")
    transaction = transaction_for(shop)
    if valid_role:
        assert next(transaction) is connection
        with pytest.raises(StopIteration):
            next(transaction)
    else:
        with pytest.raises(RuntimeError, match=f"{variable} must use a non-owner"):
            next(transaction)
    assert urls == [f"postgresql+psycopg://inventory_api@db/{variable}"]
    config, login_check = connection.execute.call_args_list
    assert str(config.args[0]) == "SELECT set_config('app.organisation_id', :shop, true)"
    assert config.args[1] == {"shop": str(shop) if shop else ""}
    assert login_check.args == (shop_session._RUNTIME_LOGIN,)
    engine.begin.return_value.__exit__.assert_called_once()


def test_products_openapi_documents_development_header_and_missing_shop():
    operation = app.openapi()["paths"]["/products"]["post"]
    header = next(p for p in operation["parameters"] if p["name"] == "X-Organisation-ID")
    assert header["in"] == "header"
    assert not header["required"]
    assert "local development only" in header["description"]
    assert "403" in operation["responses"]


def test_development_shop_setting_is_the_fallback_in_development_only(monkeypatch):
    request = Request({"type": "http"})
    default, header = uuid4(), uuid4()
    monkeypatch.setenv("DEV_ORGANISATION_ID", str(default))
    monkeypatch.delenv("APP_ENV", raising=False)
    assert shop_session._request_shop(request) is None
    monkeypatch.setenv("APP_ENV", "development")
    assert shop_session._request_shop(request) == default
    assert shop_session._request_shop(request, str(header)) == header
