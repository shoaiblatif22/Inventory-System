"""The 63 design checks against a disposable PostgreSQL 18 database at Alembic head."""

import os
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from time import monotonic, sleep
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.script import ScriptDirectory
from fastapi import FastAPI
from fastapi.testclient import TestClient
from psycopg import errors, sql
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError

from app.__main__ import app
from app.modules.stock.repository import ProductRepository
from app.platform.shop_session import ShopConnection, _runtime_engine
from app.tests.integration.database import config, connect, upgrade_head
from app.worker.__main__ import prune_expired_keys

SHOP = "SELECT set_config('app.organisation_id', %s, true)"
RELAY = (
    "SELECT id FROM outbox WHERE published_at IS NULL AND available_at <= now() "
    "ORDER BY available_at, id LIMIT %s FOR UPDATE SKIP LOCKED"
)
LINE_SQL = (
    "INSERT INTO sale_lines (organisation_id, sale_id, product_id, source, description, "
    "quantity, unit_price_pence, vat_rate_code, vat_rate_bp, entry_id) "
    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)"
)


@pytest.fixture
def shops(migrated_db):
    with connect(migrated_db) as conn:
        org_a, org_b = uuid4(), uuid4()
        conn.execute(
            "INSERT INTO organisations (id, name) VALUES (%s, 'Shop A'), (%s, 'Shop B')",
            (org_a, org_b),
        )
        product_sql = (
            "INSERT INTO products (organisation_id, sku, name, price_pence) "
            "VALUES (%s, 'COKE-330', 'Coca-Cola 330ml can', %s) RETURNING id"
        )
        prod_a = one(conn, product_sql, (org_a, 90))
        prod_b = one(conn, product_sql, (org_b, 95))
        conn.commit()
        yield conn, org_a, org_b, prod_a, prod_b


def one(conn, statement, params=()):
    return conn.execute(statement, params).fetchone()[0]


def check(conn, statement, params=(), *, error=None):
    """Isolate each expected violation so it cannot abort the surrounding test."""
    if error is None:
        conn.execute(statement, params)
    else:
        with pytest.raises(error), conn.transaction():
            conn.execute(statement, params)


def as_app(conn, org):
    conn.execute("SET LOCAL ROLE inventory_app")
    conn.execute(SHOP, (str(org),))


def sale_line(conn, org, sale, product, *, entry=None, price=90):
    row = conn.execute(
        LINE_SQL + " ON CONFLICT (organisation_id, entry_id) DO NOTHING RETURNING id",
        (org, sale, product, "scan", None, 1, price, "standard", 2000, entry or uuid4()),
    ).fetchone()
    return row[0] if row else None


V2_TABLES = {
    "organisations", "products", "product_identifiers", "quick_keys", "sales", "sale_lines",
    "stock_takes", "stock_take_counts", "stock_movements", "idempotency_keys", "outbox", "inbox",
    "accounting_connections", "accounting_mappings", "accounting_sync_jobs", "product_imports",
}
V2_INDEXES = {
    "products_name_trgm", "products_sku_trgm", "product_identifiers_product", "sale_lines_sale",
    "sale_lines_product", "stock_take_counts_take", "stock_movements_product",
    "idempotency_keys_expiry", "outbox_due", "inbox_processed", "accounting_connections_one_live",
    "accounting_sync_jobs_status",
}


def test_head_installs_v2_tables_policies_and_indexes(migrated_db):
    with connect(migrated_db) as conn:
        assert one(conn, "SELECT version_num FROM alembic_version") == (
            ScriptDirectory.from_config(config()).get_current_head()
        )
        tables = conn.execute("""
            SELECT relname FROM pg_class WHERE relnamespace = 'public'::regnamespace
                AND relkind = 'r' AND relrowsecurity
        """).fetchall()
        assert V2_TABLES <= {row[0] for row in tables}
        indexes = conn.execute("SELECT indexname FROM pg_indexes WHERE schemaname = 'public'")
        assert V2_INDEXES <= {row[0] for row in indexes}
        policies = set(conn.execute("""
            SELECT tablename, policyname FROM pg_policies WHERE schemaname = 'public'
        """).fetchall())
        assert {(table, "tenant_isolation") for table in V2_TABLES} <= policies
        assert ("outbox", "outbox_relay") in policies
        assert not one(conn, "SELECT has_table_privilege('inventory_app', 'alembic_version', 'UPDATE')")
        assert not one(conn, "SELECT has_table_privilege('inventory_worker', 'alembic_version', 'UPDATE')")


def test_second_upgrade_leaves_catalog_and_data_unchanged(shops):
    conn, _, _, _, _ = shops

    def snapshot():
        return (
            conn.execute("SELECT oid, xmin FROM pg_class WHERE relnamespace = 'public'::regnamespace "
                         "ORDER BY oid").fetchall(),
            conn.execute("SELECT oid, xmin FROM pg_policy ORDER BY oid").fetchall(),
            conn.execute("SELECT version_num, xmin FROM alembic_version").fetchall(),
            conn.execute("SELECT *, xmin FROM products ORDER BY id").fetchall(),
        )

    before = snapshot()
    conn.commit()
    upgrade_head()
    assert snapshot() == before


def test_head_upgrades_empty_legacy_catalogue(empty_db):
    command.upgrade(config(), "0001_inventory")
    with connect(empty_db) as conn:
        assert one(conn, "SELECT count(*) FROM inventory.products") == 0

    upgrade_head()

    with connect(empty_db) as conn:
        assert one(conn, "SELECT to_regnamespace('inventory')") is None
        assert one(conn, "SELECT count(*) FROM public.products") == 0
        assert one(conn, "SELECT version_num FROM alembic_version") == (
            ScriptDirectory.from_config(config()).get_current_head()
        )


def test_v2_refuses_to_drop_populated_legacy_catalogue(empty_db):
    command.upgrade(config(), "0001_inventory")
    with connect(empty_db) as conn:
        conn.execute("INSERT INTO inventory.products (sku, name) VALUES ('EX-1', 'Example')")
    with pytest.raises(DBAPIError, match=r"Export and assign legacy inventory\.products rows"):
        command.upgrade(config(), "0002_schema_v2")
    with connect(empty_db) as conn:
        assert one(conn, "SELECT sku FROM inventory.products") == "EX-1"
        assert one(conn, "SELECT version_num FROM alembic_version") == "0001_inventory"


def test_v2_downgrade_and_reupgrade(empty_db):
    command.upgrade(config(), "0002_schema_v2")
    command.downgrade(config(), "0001_inventory")
    with connect(empty_db) as conn:
        assert one(conn, "SELECT to_regclass('public.organisations')") is None
        assert one(conn, "SELECT count(*) FROM inventory.products") == 0
    command.upgrade(config(), "0002_schema_v2")
    with connect(empty_db) as conn:
        assert one(conn, "SELECT count(*) FROM public.organisations") == 0


def test_catalogue(shops):
    conn, org_a, org_b, prod_a, prod_b = shops
    assert one(conn, "SELECT count(*) FROM products WHERE sku = 'COKE-330'") == 2
    barcode_sql = "INSERT INTO product_identifiers (organisation_id, value, product_id, kind) "
    check(conn, barcode_sql + "VALUES (%s, '5000112637922', %s, 'gtin'), "
          "(%s, '5000112637922', %s, 'gtin')", (org_a, prod_a, org_b, prod_b))
    check(conn, barcode_sql + "VALUES (%s, '5000112637922', %s, 'gtin')", (org_a, prod_a),
          error=errors.UniqueViolation)
    check(conn, barcode_sql + "VALUES (%s, 'X-1', %s, 'gtin')", (org_a, prod_b),
          error=errors.ForeignKeyViolation)
    case_sql = (
        "INSERT INTO product_identifiers (organisation_id, value, product_id, kind, units_per_scan) "
        "VALUES (%s, %s, %s, 'gtin', %s)"
    )
    check(conn, case_sql, (org_a, '5000112637939', prod_a, 12))
    check(conn, case_sql, (org_a, 'X-2', prod_a, 0), error=errors.CheckViolation)
    check(conn, "INSERT INTO quick_keys (organisation_id, position, product_id) VALUES (%s, 0, %s)",
          (org_a, prod_b), error=errors.ForeignKeyViolation)
    assert one(conn, "SELECT count(*) FROM products WHERE organisation_id = %s "
               "AND name %% 'coca cola can'", (org_a,)) == 1
    assert one(conn, "SELECT vat_rate_code FROM products WHERE id = %s", (prod_a,)) == "standard"
    check(conn, "UPDATE products SET vat_rate_code = 'luxury' WHERE id = %s", (prod_a,),
          error=errors.CheckViolation)


def test_till(shops):
    conn, org_a, org_b, prod_a, prod_b = shops
    sale = one(conn, "INSERT INTO sales (organisation_id) VALUES (%s) RETURNING id", (org_a,))
    entry = uuid4()
    line_id = sale_line(conn, org_a, sale, prod_a, entry=entry)
    assert sale_line(conn, org_a, sale, prod_a, entry=entry) is None
    movement = (
        "INSERT INTO stock_movements (organisation_id, product_id, change_qty, movement_type, "
        "sale_line_id) VALUES (%s, %s, %s, %s, %s)"
    )
    conn.execute(movement, (org_a, prod_a, -1, "sale", line_id))
    conn.execute("UPDATE products SET quantity_on_hand = quantity_on_hand - 1 WHERE id = %s",
                 (prod_a,))
    assert one(conn, "SELECT quantity_on_hand FROM products WHERE id = %s", (prod_a,)) == -1
    check(conn, movement, (org_a, prod_a, -1, "sale", line_id), error=errors.UniqueViolation)
    check(conn, movement, (org_a, prod_a, 1, "sale", line_id), error=errors.CheckViolation)
    check(conn, movement, (org_a, prod_a, -1, "sale", None), error=errors.CheckViolation)
    check(conn, movement, (org_a, prod_a, 1, "sale_reversal", line_id))
    check(conn, LINE_SQL,
          (org_a, sale, None, "unlisted", "Handmade card", 1, 350, "zero", 0, uuid4()))
    check(conn, LINE_SQL, (org_a, sale, None, "unlisted", None, 1, 350, "zero", 0, uuid4()),
          error=errors.CheckViolation)
    check(conn, LINE_SQL, (org_a, sale, None, "scan", None, 1, 90, "standard", 2000, uuid4()),
          error=errors.CheckViolation)
    check(conn, LINE_SQL, (org_b, sale, prod_b, "scan", None, 1, 95, "standard", 2000, uuid4()),
          error=errors.ForeignKeyViolation)
    check(conn, LINE_SQL, (org_a, sale, prod_a, "scan", None, 1, 90, "zero", 2000, uuid4()),
          error=errors.CheckViolation)
    check(conn, LINE_SQL, (org_a, sale, prod_a, "scan", None, 1, 90, "standard", 0, uuid4()),
          error=errors.CheckViolation)
    check(conn, "UPDATE sales SET status = 'completed' WHERE id = %s", (sale,),
          error=errors.CheckViolation)


def test_stock_take(shops):
    conn, org_a, _, prod_a, _ = shops
    take = one(conn, "INSERT INTO stock_takes (organisation_id) VALUES (%s) RETURNING id", (org_a,))
    count = (
        "INSERT INTO stock_take_counts (organisation_id, stock_take_id, product_id, source, "
        "quantity, entry_id) VALUES (%s, %s, %s, %s, 0, %s)"
    )
    check(conn, count, (org_a, take, prod_a, "manual", uuid4()))
    check(conn, count, (org_a, take, prod_a, "scan", uuid4()), error=errors.CheckViolation)
    movement = (
        "INSERT INTO stock_movements (organisation_id, product_id, change_qty, movement_type, "
        "stock_take_id) VALUES (%s, %s, %s, 'count', %s)"
    )
    check(conn, movement, (org_a, prod_a, 5, None), error=errors.CheckViolation)
    check(conn, movement, (org_a, prod_a, 25, take))
    check(conn, movement, (org_a, prod_a, 3, take), error=errors.UniqueViolation)

    # Counted 10 at 10:00, sold 1 at 10:30, completed at 11:00: target must be 9, not 10.
    prod_c = one(conn, "INSERT INTO products (organisation_id, sku, name) "
                 "VALUES (%s, 'MUG-01', 'Mug') RETURNING id", (org_a,))
    take2 = one(conn, "INSERT INTO stock_takes (organisation_id) VALUES (%s) RETURNING id", (org_a,))
    conn.execute(
        "INSERT INTO stock_take_counts (organisation_id, stock_take_id, product_id, source, "
        "quantity, entry_id, created_at) "
        "VALUES (%s, %s, %s, 'manual', 10, %s, now() - interval '60 minutes')",
        (org_a, take2, prod_c, uuid4()),
    )
    sale = one(conn, "INSERT INTO sales (organisation_id) VALUES (%s) RETURNING id", (org_a,))
    mug_line = sale_line(conn, org_a, sale, prod_c, price=800)
    conn.execute(
        "INSERT INTO stock_movements (organisation_id, product_id, change_qty, movement_type, "
        "sale_line_id, created_at) VALUES (%s, %s, -1, 'sale', %s, now() - interval '30 minutes')",
        (org_a, prod_c, mug_line),
    )
    assert one(conn, """
        WITH counted AS (
            SELECT product_id, sum(quantity) AS qty, max(created_at) AS counted_at
            FROM stock_take_counts WHERE stock_take_id = %s GROUP BY product_id)
        SELECT c.qty + COALESCE((
            SELECT sum(m.change_qty) FROM stock_movements m
            WHERE m.product_id = c.product_id AND m.movement_type <> 'count'
              AND m.created_at > c.counted_at), 0)
        FROM counted c WHERE c.product_id = %s
        """, (take2, prod_c)) == 9


def test_outbox_and_inbox(shops, migrated_db):
    conn, org_a, org_b, _, _ = shops
    marker = str(uuid4())
    with conn.transaction(force_rollback=True):
        conn.execute("INSERT INTO sales (organisation_id) VALUES (%s)", (org_a,))
        conn.execute(
            "INSERT INTO outbox (organisation_id, exchange, routing_key, payload) "
            "VALUES (%s, 'events', 'sale.completed', jsonb_build_object('marker', %s::text))",
            (org_a, marker),
        )
    assert one(conn, "SELECT count(*) FROM outbox WHERE payload->>'marker' = %s", (marker,)) == 0

    outbox_sql = (
        "INSERT INTO outbox (organisation_id, exchange, routing_key, payload) "
        "VALUES (%s, 'events', 'sale.completed', '{}') RETURNING id"
    )
    due_a, due_b = (one(conn, outbox_sql, (org,)) for org in (org_a, org_b))
    delayed = one(conn,
                  "INSERT INTO outbox (organisation_id, exchange, routing_key, payload, available_at) "
                  "VALUES (%s, 'jobs', 'accounting.sync', '{}', now() + interval '10 minutes') "
                  "RETURNING id", (org_a,))
    conn.commit()
    with conn.transaction(force_rollback=True):
        due_ids = {row[0] for row in conn.execute(RELAY, (1000,))}
    assert delayed not in due_ids
    assert {due_a, due_b} <= due_ids

    with connect(migrated_db) as w1, connect(migrated_db) as w2:
        for worker in (w1, w2):
            worker.execute("SET ROLE inventory_worker")
            worker.commit()
        assert one(w1, RELAY, (1,)) != one(w2, RELAY, (1,))  # SKIP LOCKED
        w1.rollback()
        w2.rollback()
        assert one(w1, "SELECT count(DISTINCT organisation_id) FROM outbox") == 2
        assert one(w1, "SELECT count(*) FROM products") == 0
        assert one(w1, "UPDATE outbox SET published_at = now() WHERE id = %s RETURNING id",
                   (due_b,)) == due_b

    with conn.transaction():
        as_app(conn, org_a)
        assert {row[0] for row in conn.execute("SELECT DISTINCT organisation_id FROM outbox")} == {org_a}

    msg = uuid4()
    inbox = "INSERT INTO inbox (consumer, message_id, organisation_id) VALUES (%s, %s, %s)"
    conn.execute(inbox, ("accounting-sync", msg, org_a))
    check(conn, inbox, ("accounting-sync", msg, org_a), error=errors.UniqueViolation)
    check(conn, inbox, ("low-stock-alerts", msg, org_a))


def test_idempotency_keys(shops, migrated_db):
    conn, org_a, org_b, _, _ = shops
    insert = (
        "INSERT INTO idempotency_keys (organisation_id, key, request_method, request_path, "
        "request_hash) VALUES (%s, %s, 'POST', '/api/v1/products', 'abc')"
    )
    key_sql = insert + " ON CONFLICT DO NOTHING RETURNING key"
    with connect(migrated_db) as c1, connect(migrated_db) as c2:
        c1.execute(key_sql, (org_a, "key-1"))
        c2.execute("SET lock_timeout = '300ms'")
        c2.commit()
        check(c2, key_sql, (org_a, "key-1"), error=errors.LockNotAvailable)
        c1.execute("UPDATE idempotency_keys SET response_status = 201, response_body = '{\"id\": 1}' "
                   "WHERE organisation_id = %s AND key = 'key-1'", (org_a,))
        c1.commit()
        assert c2.execute(key_sql, (org_a, "key-1")).fetchone() is None
        assert one(c2, "SELECT response_status FROM idempotency_keys "
                   "WHERE organisation_id = %s AND key = 'key-1'", (org_a,)) == 201
    check(conn, insert, (org_b, "key-1"))


def test_accounting(shops, migrated_db):
    conn, org_a, org_b, _, _ = shops
    connection_sql = (
        "INSERT INTO accounting_connections (organisation_id, provider, external_tenant_id, "
        "access_token_encrypted, refresh_token_encrypted, access_expires_at) "
        "VALUES (%s, %s, %s, %s, %s, now() + interval '1 hour') RETURNING id"
    )
    check(conn, "INSERT INTO accounting_connections (organisation_id, provider, external_tenant_id) "
          "VALUES (%s, 'xero', 't-1')", (org_a,), error=errors.CheckViolation)
    qb = one(conn, connection_sql, (org_a, "quickbooks", "realm-1", b"enc-a", b"enc-r"))
    check(conn, connection_sql, (org_a, "quickbooks", "realm-2", b"enc-a", b"enc-r"),
          error=errors.UniqueViolation)
    check(conn, "UPDATE accounting_connections SET status = 'disconnected' WHERE id = %s", (qb,),
          error=errors.CheckViolation)
    check(conn, connection_sql, (org_a, "xero", "tenant-1", b"enc-a", b"enc-r"))
    mapping = ("INSERT INTO accounting_mappings (organisation_id, connection_id, local_key, external_id) "
               "VALUES (%s, %s, %s, '42')")
    check(conn, mapping, (org_a, qb, "VAT standard"), error=errors.CheckViolation)
    check(conn, mapping, (org_a, qb, "vat:standard"))
    job_sql = (
        "INSERT INTO accounting_sync_jobs (organisation_id, connection_id, kind, business_date) "
        "VALUES (%s, %s, 'daily_sales', '2026-12-15') RETURNING id"
    )
    job = one(conn, job_sql, (org_a, qb))
    check(conn, job_sql, (org_a, qb), error=errors.UniqueViolation)
    check(conn, "UPDATE accounting_sync_jobs SET status = 'succeeded' WHERE id = %s", (job,),
          error=errors.CheckViolation)
    check(conn, "UPDATE accounting_sync_jobs SET status = 'failed' WHERE id = %s", (job,),
          error=errors.CheckViolation)
    check(conn, job_sql, (org_b, qb), error=errors.ForeignKeyViolation)
    assert len(str(job)) <= 50  # QuickBooks requestid limit
    conn.commit()

    # The worker gets its shop from a message header and schedules a delayed retry.
    with connect(migrated_db) as worker:
        worker.execute("SET ROLE inventory_worker")
        worker.commit()
        with worker.transaction():
            worker.execute(SHOP, (str(org_a),))
            worker.execute(
                "INSERT INTO inbox (consumer, message_id, organisation_id) "
                "VALUES ('accounting-sync', %s, %s)", (uuid4(), org_a),
            )
            worker.execute(
                "UPDATE accounting_sync_jobs SET status = 'retrying', attempts = attempts + 1, "
                "next_attempt_at = now() + interval '40 seconds', last_error = 'HTTP 503' "
                "WHERE id = %s", (job,),
            )
            worker.execute(
                "INSERT INTO outbox (organisation_id, exchange, routing_key, payload, available_at) "
                "VALUES (%s, 'jobs', 'accounting.sync', jsonb_build_object('job_id', %s::text), "
                "now() + interval '40 seconds')", (org_a, str(job)),
            )
        with worker.transaction():
            worker.execute(SHOP, (str(org_a),))
            status = one(worker, "SELECT status FROM accounting_sync_jobs WHERE id = %s", (job,))
            pending = one(worker, "SELECT count(*) FROM outbox WHERE payload->>'job_id' = %s "
                          "AND available_at > now() AND published_at IS NULL", (str(job),))
            assert (status, pending) == ("retrying", 1)
        with worker.transaction():
            worker.execute(SHOP, (str(org_b),))
            assert worker.execute(
                "UPDATE accounting_sync_jobs SET last_error = 'x' WHERE id = %s RETURNING id", (job,),
            ).fetchall() == []

    with conn.transaction():
        as_app(conn, org_b)
        assert one(conn, "SELECT count(*) FROM accounting_connections") == 0


def test_api_row_level_security(shops):
    conn, org_a, org_b, prod_a, _ = shops
    sale = one(conn, "INSERT INTO sales (organisation_id) VALUES (%s) RETURNING id", (org_a,))
    conn.commit()
    with conn.transaction():
        conn.execute("SET LOCAL ROLE inventory_app")
        assert one(conn, "SELECT count(*) FROM products") == 0
    with conn.transaction():
        as_app(conn, org_a)
        assert {row[0] for row in conn.execute("SELECT organisation_id FROM products")} == {org_a}
        check(conn, "INSERT INTO products (organisation_id, sku, name) VALUES (%s, 'X', 'X')",
              (org_b,), error=errors.InsufficientPrivilege)
        check(conn, "INSERT INTO products (organisation_id, sku, name) VALUES (%s, 'APP-1', 'App')",
              (org_a,))
        check(conn, LINE_SQL, (org_a, sale, prod_a, "manual", None, 2, 90, "standard", 2000, uuid4()))
    with conn.transaction():
        as_app(conn, org_b)
        assert one(conn, "SELECT count(*) FROM sale_lines") == 0


@pytest.fixture
def api_shop_database(shops, monkeypatch):
    admin, org_a, org_b, _, _ = shops
    login, password = f"shop_api_{uuid4().hex}", uuid4().hex
    admin_url = make_url(os.environ["DATABASE_URL"])
    runtime_url = admin_url.set(username=login, password=password).render_as_string(
        hide_password=False,
    )
    admin.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {} IN ROLE inventory_app").format(
        sql.Identifier(login), sql.Literal(password),
    ))
    admin.commit()
    monkeypatch.setenv("DATABASE_URL", runtime_url)
    try:
        yield org_a, org_b, login, runtime_url, admin_url.render_as_string(hide_password=False)
    finally:
        _runtime_engine(runtime_url).dispose()
        admin.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(login)))
        admin.commit()


def test_shop_transaction_isolates_unfiltered_queries_and_writes(api_shop_database, monkeypatch):
    org_a, org_b, login, url, _ = api_shop_database
    monkeypatch.setenv("APP_ENV", "development")
    probe = FastAPI()

    @probe.middleware("http")
    async def verified_identity(request, call_next):
        if request.url.path == "/signed-in":
            request.state.organisation_id = org_a
        return await call_next(request)

    @probe.get("/signed-in")
    @probe.get("/anonymous")
    def inspect(connection: ShopConnection):
        context = connection.execute(text("""
            SELECT current_setting('app.organisation_id'), session_user, pg_backend_pid(),
                   row_security_active('public.products')
        """)).one()
        rows = connection.execute(text("SELECT organisation_id FROM public.products")).scalars()
        return {"context": list(context), "rows": list(rows), "transaction": connection.in_transaction()}

    @probe.post("/insert/{shop_id}")
    def insert(shop_id: UUID, connection: ShopConnection):
        connection.execute(text("""
            INSERT INTO public.products (organisation_id, sku, name) VALUES (:shop, 'X', 'X')
        """), {"shop": shop_id})

    with TestClient(probe) as client:
        signed_in = client.get("/signed-in", headers={"X-Organisation-ID": str(org_b)}).json()
        pid = signed_in["context"][2]
        assert signed_in == {
            "context": [str(org_a), login, pid, True], "rows": [str(org_a)], "transaction": True,
        }
        with _runtime_engine(url).connect() as connection:
            assert connection.execute(text("""
                SELECT NULLIF(current_setting('app.organisation_id', true), ''), pg_backend_pid()
            """)).one() == (None, pid)

        anonymous = client.get("/anonymous").json()
        assert anonymous == {"context": ["", login, pid, True], "rows": [], "transaction": True}
        for headers in ({"X-Organisation-ID": str(org_a)}, {}):
            with pytest.raises(DBAPIError) as rejected:
                client.post(f"/insert/{org_b}", headers=headers)
            assert isinstance(rejected.value.orig, errors.InsufficientPrivilege)
        assert client.get("/anonymous").json() == anonymous


def test_product_routes_use_shop_sessions(api_shop_database, monkeypatch):
    org_a, org_b, _, _, admin_url = api_shop_database
    monkeypatch.setenv("APP_ENV", "development")
    shop_a = {"X-Organisation-ID": str(org_a)}
    shop_b = {"X-Organisation-ID": str(org_b)}
    product = {
        "sku": "SHOP-A", "name": "A widget", "quantity": 0, "price_pence": 100,
        "vat_rate": "standard", "archived": False,
    }
    with TestClient(app) as client:
        assert client.post("/products", headers=shop_a, json=product).status_code == 201
        assert client.post("/products", headers=shop_a, json=product).status_code == 409
        assert client.post("/products/SHOP-A/stock", headers=shop_b, json={"delta": 1}).status_code == 404
        assert client.post("/products/SHOP-A/stock", headers=shop_a, json={"delta": 5}).json() == {
            **product, "quantity": 5,
        }
        assert client.get("/products/SHOP-A", headers=shop_a).json() == {**product, "quantity": 5}
        assert client.get("/products/SHOP-A", headers=shop_b).status_code == 404
        assert client.patch(
            "/products/SHOP-A", headers=shop_b, json={"price_pence": 1}
        ).status_code == 404
        assert client.patch(
            "/products/SHOP-A", headers=shop_a, json={"price_pence": 150}
        ).json()["price_pence"] == 150
        assert [row["sku"] for row in client.get("/products", headers=shop_b).json()] == [
            "COKE-330",
        ]
        assert client.get("/products").json() == []
        assert client.post("/products", json=product).status_code == 403
        assert client.get("/products", headers={"X-Organisation-ID": "invalid"}).status_code == 422
        monkeypatch.setenv("APP_ENV", "production")
        assert client.get("/products", headers=shop_a).json() == []

        monkeypatch.setenv("DATABASE_URL", admin_url)
        try:
            with pytest.raises(RuntimeError, match="non-owner inventory_app login"):
                client.get("/products")
        finally:
            _runtime_engine(admin_url).dispose()


def test_same_sku_can_be_created_in_another_shop(api_shop_database, monkeypatch):
    org_a, org_b, _, _, _ = api_shop_database
    monkeypatch.setenv("APP_ENV", "development")
    product = {"sku": "SHARED", "name": "Shared", "price_pence": 100}
    with TestClient(app) as client:
        first = client.post("/products", headers={"X-Organisation-ID": str(org_a)}, json=product)
        second = client.post("/products", headers={"X-Organisation-ID": str(org_b)}, json=product)
        repeat = client.post("/products", headers={"X-Organisation-ID": str(org_a)}, json=product)

    assert (first.status_code, second.status_code, repeat.status_code) == (201, 201, 409)


def test_price_change_keeps_price_on_past_sale_lines(api_shop_database, monkeypatch):
    org_a, _, _, _, admin_url = api_shop_database
    monkeypatch.setenv("APP_ENV", "development")
    shop = {"X-Organisation-ID": str(org_a)}
    with TestClient(app) as client:
        body = {"sku": "SOLD", "name": "Sold item", "price_pence": 100}
        assert client.post("/products", headers=shop, json=body).status_code == 201
        with connect(make_url(admin_url)) as admin:
            product_id = one(admin, "SELECT id FROM products WHERE sku = 'SOLD' AND organisation_id = %s",
                             (org_a,))
            sale = one(admin, "INSERT INTO sales (organisation_id) VALUES (%s) RETURNING id", (org_a,))
            sale_line(admin, org_a, sale, product_id, price=100)
            admin.commit()

            changed = client.patch("/products/SOLD", headers=shop, json={"price_pence": 250})

            assert changed.json()["price_pence"] == 250
            assert one(admin, "SELECT unit_price_pence FROM sale_lines WHERE product_id = %s",
                       (product_id,)) == 100


def test_product_list_paginates_and_filters_in_postgres(api_shop_database, monkeypatch):
    org_a, _, _, _, _ = api_shop_database
    monkeypatch.setenv("APP_ENV", "development")
    shop = {"X-Organisation-ID": str(org_a)}
    with TestClient(app) as client:
        for sku in ("P-1", "P-2", "P-3"):
            body = {"sku": sku, "name": "Item", "price_pence": 100}
            assert client.post("/products", headers=shop, json=body).status_code == 201
        archived = client.patch("/products/P-2", headers=shop, json={"archived": True})
        assert archived.json()["archived"] is True

        def skus(**params):
            response = client.get("/products", headers=shop, params=params)
            return [row["sku"] for row in response.json()]

        assert skus(sku="P-1") == ["P-1"]
        assert skus(archived=True) == ["P-2"]
        assert "P-2" not in skus(archived=False)
        assert skus(sku="P-1", limit=1) == ["P-1"]
        assert skus(archived=True, limit=1, offset=1) == []


def test_keyed_product_create_waits_for_in_flight_request(api_shop_database, monkeypatch):
    shop, _, login, _, admin_url = api_shop_database
    monkeypatch.setenv("APP_ENV", "development")
    headers = {"X-Organisation-ID": str(shop), "Idempotency-Key": "create-once"}
    product = {"sku": "ONCE", "name": "A widget", "quantity": 0, "price_pence": 100}
    work_done, allow_commit = Event(), Event()
    create = ProductRepository.create
    calls = []

    def paused_create(repository, shop, payload):
        calls.append(payload)
        result = create(repository, shop, payload)
        work_done.set()
        assert allow_commit.wait(timeout=15)
        return result

    monkeypatch.setattr(ProductRepository, "create", paused_create)
    with (
        TestClient(app) as client,
        ThreadPoolExecutor(max_workers=2) as executor,
        connect(make_url(admin_url), autocommit=True) as admin,
    ):
        def post():
            return client.post("/products", headers=headers, json=product)

        first = executor.submit(post)
        try:
            assert work_done.wait(timeout=5)
            duplicate = executor.submit(post)
            deadline = monotonic() + 5
            while not one(admin, """
                SELECT EXISTS (
                    SELECT FROM pg_stat_activity WHERE usename = %s
                    AND strpos(query, 'INSERT INTO public.idempotency_keys') > 0
                    AND cardinality(pg_blocking_pids(pid)) > 0
                )
            """, (login,)):
                assert not duplicate.done(), "Duplicate returned before the first committed"
                assert monotonic() < deadline, "Duplicate never waited on the reservation"
                sleep(0.02)
        finally:
            allow_commit.set()

        original, replay = first.result(timeout=5), duplicate.result(timeout=5)
        assert original.status_code == replay.status_code == 201
        assert original.json() == replay.json() == {
            **product, "vat_rate": "standard", "archived": False,
        }
        assert original.content == replay.content
        assert len(calls) == 1
        assert one(admin, "SELECT count(*) FROM products WHERE sku = 'ONCE'") == 1
        assert one(admin, "SELECT count(*) FROM idempotency_keys WHERE key = 'create-once'") == 1


def test_keyed_stock_replays_response_and_rejects_changed_body_or_path(
    api_shop_database, monkeypatch,
):
    shop_a, shop_b, _, _, _ = api_shop_database
    monkeypatch.setenv("APP_ENV", "development")
    unkeyed = {"X-Organisation-ID": str(shop_a)}
    headers = {**unkeyed, "Idempotency-Key": "stock-adjustment"}
    path = "/products/COKE-330/stock"
    with TestClient(app) as client:
        first = client.post(path, headers=headers, json={"delta": 3})
        assert first.status_code == 200
        assert first.json()["quantity"] == 3
        assert client.post(path, headers=headers, json={"delta": 1}).status_code == 422
        other = client.post("/products/OTHER/stock", headers=headers, json={"delta": 3})
        assert other.status_code == 422
        assert client.get("/products/COKE-330", headers=headers).json()["quantity"] == 3

        assert client.post(path, headers=unkeyed, json={"delta": 6}).json()["quantity"] == 9
        replay = client.post(path, headers=headers, json={"delta": 3})
        assert replay.status_code == first.status_code
        assert replay.json() == first.json()
        assert client.get("/products/COKE-330", headers=headers).json()["quantity"] == 9
        other_shop = {**headers, "X-Organisation-ID": str(shop_b)}
        assert client.post(path, headers=other_shop, json={"delta": 1}).json()["quantity"] == 1


def test_keyed_post_replays_business_rejection(api_shop_database, monkeypatch):
    shop, _, _, _, _ = api_shop_database
    monkeypatch.setenv("APP_ENV", "development")
    unkeyed = {"X-Organisation-ID": str(shop)}
    headers = {**unkeyed, "Idempotency-Key": "not-found"}
    path = "/products/NEW/stock"
    with TestClient(app) as client:
        first = client.post(path, headers=headers, json={"delta": 1})
        assert first.status_code == 404
        product = {"sku": "NEW", "name": "New product", "price_pence": 100}
        assert client.post("/products", headers=unkeyed, json=product).status_code == 201
        replay = client.post(path, headers=headers, json={"delta": 1})
        assert replay.status_code == 404
        assert replay.json() == first.json()
        assert client.get("/products/NEW", headers=headers).json()["quantity"] == 0


def test_failed_keyed_post_rolls_back_reservation_and_work(api_shop_database, monkeypatch):
    shop, _, _, _, admin_url = api_shop_database
    monkeypatch.setenv("APP_ENV", "development")
    headers = {"X-Organisation-ID": str(shop), "Idempotency-Key": "rollback"}
    product = {"sku": "RETRY", "name": "Retry me", "price_pence": 100}
    create = ProductRepository.create

    def broken_create(repository, shop, payload):
        create(repository, shop, payload)
        raise RuntimeError("Work failed")

    with TestClient(app) as client:
        with monkeypatch.context() as patch:
            patch.setattr(ProductRepository, "create", broken_create)
            with pytest.raises(RuntimeError, match="Work failed"):
                client.post("/products", headers=headers, json=product)
        with connect(make_url(admin_url)) as admin:
            assert one(admin, "SELECT count(*) FROM products WHERE sku = 'RETRY'") == 0
            assert one(admin, "SELECT count(*) FROM idempotency_keys WHERE key = 'rollback'") == 0
        assert client.post("/products", headers=headers, json=product).status_code == 201


def test_worker_prunes_only_expired_keys_across_shops(shops, migrated_db):
    admin, org_a, org_b, _, _ = shops
    admin.execute("""
        INSERT INTO idempotency_keys
            (organisation_id, key, request_method, request_path, request_hash, created_at, expires_at)
        VALUES (%s, 'old-a', 'POST', '/products', 'hash', now() - interval '25 hours',
                now() - interval '1 hour'),
               (%s, 'old-b', 'POST', '/products', 'hash', now() - interval '26 hours',
                now() - interval '2 hours')
    """, (org_a, org_b))
    admin.execute("""
        INSERT INTO idempotency_keys (organisation_id, key, request_method, request_path, request_hash)
        VALUES (%s, 'fresh', 'POST', '/products', 'hash')
    """, (org_b,))
    admin.commit()
    with admin.transaction():
        as_app(admin, org_a)
        check(admin, "SELECT public.prune_expired_idempotency_keys()",
              error=errors.InsufficientPrivilege)

    database = create_engine(migrated_db, connect_args={"options": "-c role=inventory_worker"})
    try:
        with database.connect() as worker:
            assert worker.execute(text("SELECT count(*) FROM public.idempotency_keys")).scalar() == 0
        prune_expired_keys(database)
    finally:
        database.dispose()
    assert admin.execute("SELECT key FROM idempotency_keys").fetchall() == [("fresh",)]


def test_deleting_product_with_history_archives_it_and_restore_brings_it_back(
    api_shop_database, monkeypatch,
):
    org_a, _, _, _, admin_url = api_shop_database
    monkeypatch.setenv("APP_ENV", "development")
    shop = {"X-Organisation-ID": str(org_a)}
    with TestClient(app) as client:
        client.post("/products", headers=shop, json={"sku": "MOVED", "name": "Moved", "price_pence": 100})
        with connect(make_url(admin_url)) as admin:
            product_id = one(admin, "SELECT id FROM products WHERE sku = 'MOVED' AND organisation_id = %s",
                             (org_a,))
            admin.execute(
                "INSERT INTO stock_movements (organisation_id, product_id, change_qty, movement_type) "
                "VALUES (%s, %s, 5, 'receipt')", (org_a, product_id),
            )
            admin.commit()

        deleted = client.delete("/products/MOVED", headers=shop)
        hidden = client.get("/products", headers=shop).json()
        archived_list = client.get("/products", headers=shop, params={"archived": True}).json()
        restored = client.patch("/products/MOVED", headers=shop, json={"archived": False})
        listed = client.get("/products", headers=shop).json()

    assert deleted.status_code == 200
    assert deleted.json()["archived"] is True
    assert [p["sku"] for p in hidden] == ["COKE-330"]
    assert [p["sku"] for p in archived_list] == ["MOVED"]
    assert restored.json()["archived"] is False
    assert sorted(p["sku"] for p in listed) == ["COKE-330", "MOVED"]


def test_deleting_product_with_sale_lines_archives_it(api_shop_database, monkeypatch):
    org_a, _, _, _, admin_url = api_shop_database
    monkeypatch.setenv("APP_ENV", "development")
    with connect(make_url(admin_url)) as admin:
        product_id = one(admin, "SELECT id FROM products WHERE sku = 'COKE-330' AND organisation_id = %s",
                         (org_a,))
        sale = one(admin, "INSERT INTO sales (organisation_id) VALUES (%s) RETURNING id", (org_a,))
        sale_line(admin, org_a, sale, product_id)
        admin.commit()
    with TestClient(app) as client:
        deleted = client.delete("/products/COKE-330", headers={"X-Organisation-ID": str(org_a)})

    assert deleted.status_code == 200
    assert deleted.json()["archived"] is True


def test_deleting_product_without_history_removes_barcodes_and_quick_keys(
    api_shop_database, monkeypatch,
):
    org_a, org_b, _, _, admin_url = api_shop_database
    monkeypatch.setenv("APP_ENV", "development")
    with connect(make_url(admin_url)) as admin:
        product_id = one(admin, "SELECT id FROM products WHERE sku = 'COKE-330' AND organisation_id = %s",
                         (org_a,))
        admin.execute("INSERT INTO product_identifiers (organisation_id, value, product_id, kind) "
                      "VALUES (%s, '5000112637922', %s, 'gtin')", (org_a, product_id))
        admin.execute("INSERT INTO quick_keys (organisation_id, position, product_id) "
                      "VALUES (%s, 0, %s)", (org_a, product_id))
        admin.commit()
        with TestClient(app) as client:
            deleted = client.delete("/products/COKE-330", headers={"X-Organisation-ID": str(org_a)})
            again = client.delete("/products/COKE-330", headers={"X-Organisation-ID": str(org_a)})

        remaining = admin.execute(
            "SELECT (SELECT count(*) FROM products WHERE organisation_id = %(a)s), "
            "(SELECT count(*) FROM product_identifiers WHERE organisation_id = %(a)s), "
            "(SELECT count(*) FROM quick_keys WHERE organisation_id = %(a)s), "
            "(SELECT count(*) FROM products WHERE organisation_id = %(b)s)",
            {"a": org_a, "b": org_b},
        ).fetchone()

    assert (deleted.status_code, again.status_code) == (204, 404)
    assert remaining == (0, 0, 0, 1)
