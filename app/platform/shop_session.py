"""Transaction-scoped PostgreSQL access for FastAPI request handlers."""

from collections.abc import Iterator
from functools import cache
from typing import Annotated
from uuid import UUID

from fastapi import Depends, Header, HTTPException, Request
from sqlalchemy import Connection, Engine, create_engine, text

from app.config import load_settings

# Validate the login, not a role an administrator could switch into after connecting.
_RUNTIME_LOGIN = text("""
    SELECT rolcanlogin AND NOT (rolsuper OR rolbypassrls OR rolcreaterole
                               OR rolcreatedb OR rolreplication)
       AND session_user = current_user
       AND pg_has_role(oid, 'inventory_app', 'USAGE')
       AND NOT EXISTS (
           SELECT FROM pg_catalog.pg_roles privileged
           WHERE privileged.rolname IN ('inventory_worker', 'rds_superuser')
             AND pg_has_role(login.oid, privileged.oid, 'MEMBER')
       )
       AND NOT EXISTS (
           SELECT FROM pg_catalog.pg_class tables
           JOIN pg_catalog.pg_namespace ns ON ns.oid = tables.relnamespace
           WHERE ns.nspname = 'public' AND tables.relkind IN ('r', 'p')
             AND pg_has_role(login.oid, tables.relowner, 'MEMBER')
       )
    FROM pg_catalog.pg_roles login WHERE rolname = session_user
""")


@cache
def _runtime_engine(url: str) -> Engine:
    return create_engine(url, isolation_level="READ COMMITTED")


def _request_shop(
    request: Request,
    dev_shop: Annotated[str | None, Header(
        alias="X-Organisation-ID",
        description="Shop UUID for local development only (APP_ENV=development). "
        "Ignored otherwise and never overrides a verified shop.",
    )] = None,
) -> UUID | None:
    # Only trusted authentication code may populate this request state.
    verified_shop: UUID | None = getattr(request.state, "organisation_id", None)
    if verified_shop is not None:
        return verified_shop
    settings = load_settings()
    if settings.app_env != "development":
        return None
    if dev_shop is None:
        return settings.dev_organisation_id
    try:
        return UUID(dev_shop)
    except ValueError as exc:
        raise HTTPException(422, "X-Organisation-ID must be a UUID") from exc


def shop_transaction(
    shop: Annotated[UUID | None, Depends(_request_shop)],
) -> Iterator[Connection]:
    with _runtime_engine(load_settings().require_database_url()).begin() as connection:
        # Explicitly clear the shop for anonymous requests, even on a reused connection.
        connection.execute(
            text("SELECT set_config('app.organisation_id', :shop, true)"),
            {"shop": str(shop) if shop is not None else ""},
        )
        if not connection.execute(_RUNTIME_LOGIN).scalar_one():
            raise RuntimeError("API DATABASE_URL must use a non-owner inventory_app login")
        yield connection


ShopConnection = Annotated[Connection, Depends(shop_transaction, scope="function")]
