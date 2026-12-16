"""Behaviour tests for schema.sql against a real Postgres.

Point DSN at a fresh database with schema.sql loaded, then run:
    python3 test_schema.py
Each check runs in its own savepoint, so an expected failure doesn't stop the rest.
"""
import uuid
import psycopg

DSN = "host=/tmp/pgtest port=55432 user=postgres dbname=inventory"
# For the Docker setup:
# DSN = "host=localhost port=5432 user=postgres password=devpassword dbname=inventory"

results = []
section_name = [""]


def section(name):
    section_name[0] = name
    results.append((None, name, "", ""))


def check(conn, label, sql, params=(), expect="ok", setup=()):
    """Run sql in a savepoint. expect is 'ok' or the Postgres error class name.
    setup is a list of (sql, params) run first in the same transaction."""
    try:
        with conn.transaction():
            for stmt in setup:
                conn.execute(*stmt)
            conn.execute(sql, params)
        outcome = "ok"
    except psycopg.Error as e:
        outcome = type(e).__name__
    results.append((outcome == expect, label, expect, outcome))


def expect_value(label, expected, actual):
    results.append((expected == actual, label, str(expected), str(actual)))


def q(conn, sql, params=()):
    cur = conn.execute(sql, params)
    return cur.fetchall() if cur.description else None


def one(conn, sql, params=()):
    return q(conn, sql, params)[0][0]


SHOP = "SELECT set_config('app.organisation_id', %s, true)"
RELAY = ("SELECT id FROM outbox WHERE published_at IS NULL AND available_at <= now() "
         "ORDER BY available_at, id LIMIT %s FOR UPDATE SKIP LOCKED")
LINE_SQL = ("INSERT INTO sale_lines (organisation_id, sale_id, product_id, source, description, "
            "quantity, unit_price_pence, vat_rate_code, vat_rate_bp, entry_id) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)")


def as_app(org):
    """Setup steps: act as the API role for one shop, for this transaction only."""
    return [("SET LOCAL ROLE inventory_app", ()), (SHOP, (str(org),))]


def sale_line(conn, org, sale, product, entry=None, price=90):
    """Insert a scanned standard-rate line; returns its id, or None if entry_id was seen."""
    rows = q(conn, LINE_SQL + " ON CONFLICT (organisation_id, entry_id) DO NOTHING RETURNING id",
             (org, sale, product, "scan", None, 1, price, "standard", 2000, entry or uuid.uuid4()))
    return rows[0][0] if rows else None


with psycopg.connect(DSN) as conn:
    org_a, org_b = uuid.uuid4(), uuid.uuid4()
    q(conn, "INSERT INTO organisations (id, name) VALUES (%s, 'Shop A'), (%s, 'Shop B')", (org_a, org_b))
    prod_a = one(conn, "INSERT INTO products (organisation_id, sku, name, price_pence) "
                       "VALUES (%s, 'COKE-330', 'Coca-Cola 330ml can', 90) RETURNING id", (org_a,))
    prod_b = one(conn, "INSERT INTO products (organisation_id, sku, name, price_pence) "
                       "VALUES (%s, 'COKE-330', 'Coca-Cola 330ml can', 95) RETURNING id", (org_b,))
    conn.commit()

    # ------------------------------------------------------------------ catalogue
    section("Catalogue")
    expect_value("same SKU in two shops is allowed", 2,
                 one(conn, "SELECT count(*) FROM products WHERE sku = 'COKE-330'"))
    check(conn, "same barcode in two different shops is allowed",
          "INSERT INTO product_identifiers (organisation_id, value, product_id, kind) "
          "VALUES (%s, '5000112637922', %s, 'gtin'), (%s, '5000112637922', %s, 'gtin')",
          (org_a, prod_a, org_b, prod_b))
    check(conn, "same barcode twice in one shop is rejected",
          "INSERT INTO product_identifiers (organisation_id, value, product_id, kind) "
          "VALUES (%s, '5000112637922', %s, 'gtin')", (org_a, prod_a), expect="UniqueViolation")
    check(conn, "barcode can't point at another shop's product",
          "INSERT INTO product_identifiers (organisation_id, value, product_id, kind) "
          "VALUES (%s, 'X-1', %s, 'gtin')", (org_a, prod_b), expect="ForeignKeyViolation")
    check(conn, "case barcode with units_per_scan = 12",
          "INSERT INTO product_identifiers (organisation_id, value, product_id, kind, units_per_scan) "
          "VALUES (%s, '5000112637939', %s, 'gtin', 12)", (org_a, prod_a))
    check(conn, "units_per_scan of 0 is rejected",
          "INSERT INTO product_identifiers (organisation_id, value, product_id, kind, units_per_scan) "
          "VALUES (%s, 'X-2', %s, 'gtin', 0)", (org_a, prod_a), expect="CheckViolation")
    check(conn, "quick key on another shop's product is rejected",
          "INSERT INTO quick_keys (organisation_id, position, product_id) VALUES (%s, 0, %s)",
          (org_a, prod_b), expect="ForeignKeyViolation")
    expect_value("fuzzy search finds a misspelt name (pg_trgm)", 1,
                 one(conn, "SELECT count(*) FROM products WHERE organisation_id = %s "
                           "AND name %% 'coca cola can'", (org_a,)))
    expect_value("new product defaults to standard-rate VAT", "standard",
                 one(conn, "SELECT vat_rate_code FROM products WHERE id = %s", (prod_a,)))
    check(conn, "unknown VAT code on a product is rejected",
          "UPDATE products SET vat_rate_code = 'luxury' WHERE id = %s", (prod_a,),
          expect="CheckViolation")
    conn.commit()

    # ------------------------------------------------------------------ till
    section("Till")
    sale = one(conn, "INSERT INTO sales (organisation_id) VALUES (%s) RETURNING id", (org_a,))
    entry = uuid.uuid4()
    line_id = sale_line(conn, org_a, sale, prod_a, entry=entry)
    expect_value("retried scan (same entry_id) adds no second line", None,
                 sale_line(conn, org_a, sale, prod_a, entry=entry))
    q(conn, "INSERT INTO stock_movements (organisation_id, product_id, change_qty, movement_type, "
            "sale_line_id) VALUES (%s, %s, -1, 'sale', %s)", (org_a, prod_a, line_id))
    q(conn, "UPDATE products SET quantity_on_hand = quantity_on_hand - 1 WHERE id = %s", (prod_a,))
    conn.commit()
    expect_value("sale with no recorded stock is allowed (goes negative)", -1,
                 one(conn, "SELECT quantity_on_hand FROM products WHERE id = %s", (prod_a,)))
    check(conn, "second 'sale' movement for the same line is rejected",
          "INSERT INTO stock_movements (organisation_id, product_id, change_qty, movement_type, "
          "sale_line_id) VALUES (%s, %s, -1, 'sale', %s)", (org_a, prod_a, line_id),
          expect="UniqueViolation")
    check(conn, "a positive 'sale' movement is rejected",
          "INSERT INTO stock_movements (organisation_id, product_id, change_qty, movement_type, "
          "sale_line_id) VALUES (%s, %s, 1, 'sale', %s)", (org_a, prod_a, line_id),
          expect="CheckViolation")
    check(conn, "a 'sale' movement without a sale line is rejected",
          "INSERT INTO stock_movements (organisation_id, product_id, change_qty, movement_type) "
          "VALUES (%s, %s, -1, 'sale')", (org_a, prod_a), expect="CheckViolation")
    check(conn, "a sale reversal for the line is allowed once",
          "INSERT INTO stock_movements (organisation_id, product_id, change_qty, movement_type, "
          "sale_line_id) VALUES (%s, %s, 1, 'sale_reversal', %s)", (org_a, prod_a, line_id))
    check(conn, "unlisted line with a description and no product is allowed", LINE_SQL,
          (org_a, sale, None, "unlisted", "Handmade card", 1, 350, "zero", 0, uuid.uuid4()))
    check(conn, "unlisted line without a description is rejected", LINE_SQL,
          (org_a, sale, None, "unlisted", None, 1, 350, "zero", 0, uuid.uuid4()),
          expect="CheckViolation")
    check(conn, "scanned line without a product is rejected", LINE_SQL,
          (org_a, sale, None, "scan", None, 1, 90, "standard", 2000, uuid.uuid4()),
          expect="CheckViolation")
    check(conn, "sale line on another shop's sale is rejected", LINE_SQL,
          (org_b, sale, prod_b, "scan", None, 1, 95, "standard", 2000, uuid.uuid4()),
          expect="ForeignKeyViolation")
    check(conn, "zero-rated line charging 20% VAT is rejected", LINE_SQL,
          (org_a, sale, prod_a, "scan", None, 1, 90, "zero", 2000, uuid.uuid4()),
          expect="CheckViolation")
    check(conn, "standard-rated line with 0% VAT is rejected", LINE_SQL,
          (org_a, sale, prod_a, "scan", None, 1, 90, "standard", 0, uuid.uuid4()),
          expect="CheckViolation")
    check(conn, "completed sale must have closed_at",
          "UPDATE sales SET status = 'completed' WHERE id = %s", (sale,), expect="CheckViolation")
    conn.commit()

    # ------------------------------------------------------------------ stock take
    section("Stock take")
    take = one(conn, "INSERT INTO stock_takes (organisation_id) VALUES (%s) RETURNING id", (org_a,))
    check(conn, "manual count of 0 ('checked, none left') is allowed",
          "INSERT INTO stock_take_counts (organisation_id, stock_take_id, product_id, source, "
          "quantity, entry_id) VALUES (%s, %s, %s, 'manual', 0, %s)", (org_a, take, prod_a, uuid.uuid4()))
    check(conn, "scan count of 0 is rejected",
          "INSERT INTO stock_take_counts (organisation_id, stock_take_id, product_id, source, "
          "quantity, entry_id) VALUES (%s, %s, %s, 'scan', 0, %s)", (org_a, take, prod_a, uuid.uuid4()),
          expect="CheckViolation")
    check(conn, "'count' movement without a stock take is rejected",
          "INSERT INTO stock_movements (organisation_id, product_id, change_qty, movement_type) "
          "VALUES (%s, %s, 5, 'count')", (org_a, prod_a), expect="CheckViolation")
    check(conn, "'count' movement for the stock take is allowed",
          "INSERT INTO stock_movements (organisation_id, product_id, change_qty, movement_type, "
          "stock_take_id) VALUES (%s, %s, 25, 'count', %s)", (org_a, prod_a, take))
    check(conn, "a second count movement for the same product and take is rejected",
          "INSERT INTO stock_movements (organisation_id, product_id, change_qty, movement_type, "
          "stock_take_id) VALUES (%s, %s, 3, 'count', %s)", (org_a, prod_a, take),
          expect="UniqueViolation")
    conn.commit()

    # Counted 10 at 10:00, sold 1 at 10:30, completed at 11:00: target must be 9, not 10.
    prod_c = one(conn, "INSERT INTO products (organisation_id, sku, name) "
                       "VALUES (%s, 'MUG-01', 'Mug') RETURNING id", (org_a,))
    take2 = one(conn, "INSERT INTO stock_takes (organisation_id) VALUES (%s) RETURNING id", (org_a,))
    q(conn, "INSERT INTO stock_take_counts (organisation_id, stock_take_id, product_id, source, "
            "quantity, entry_id, created_at) VALUES (%s, %s, %s, 'manual', 10, %s, now() - interval '60 minutes')",
      (org_a, take2, prod_c, uuid.uuid4()))
    mug_line = sale_line(conn, org_a, sale, prod_c, price=800)
    q(conn, "INSERT INTO stock_movements (organisation_id, product_id, change_qty, movement_type, "
            "sale_line_id, created_at) VALUES (%s, %s, -1, 'sale', %s, now() - interval '30 minutes')",
      (org_a, prod_c, mug_line))
    target = one(conn, """
        WITH counted AS (
            SELECT product_id, sum(quantity) AS qty, max(created_at) AS counted_at
            FROM stock_take_counts WHERE stock_take_id = %s GROUP BY product_id)
        SELECT c.qty + COALESCE((
            SELECT sum(m.change_qty) FROM stock_movements m
            WHERE m.product_id = c.product_id AND m.movement_type <> 'count'
              AND m.created_at > c.counted_at), 0)
        FROM counted c WHERE c.product_id = %s""", (take2, prod_c))
    expect_value("stock-take target subtracts sales made after counting", 9, target)
    conn.commit()

    # ------------------------------------------------------------------ outbox / inbox
    section("Outbox, inbox and idempotency keys")
    marker = str(uuid.uuid4())
    with conn.transaction(force_rollback=True):
        s = one(conn, "INSERT INTO sales (organisation_id) VALUES (%s) RETURNING id", (org_a,))
        q(conn, "INSERT INTO outbox (organisation_id, exchange, routing_key, payload) "
                "VALUES (%s, 'events', 'sale.completed', jsonb_build_object('marker', %s::text))",
          (org_a, marker))
    expect_value("rolled-back sale leaves no outbox message", 0,
                 one(conn, "SELECT count(*) FROM outbox WHERE payload->>'marker' = %s", (marker,)))

    due_a = one(conn, "INSERT INTO outbox (organisation_id, exchange, routing_key, payload) "
                      "VALUES (%s, 'events', 'sale.completed', '{}') RETURNING id", (org_a,))
    due_b = one(conn, "INSERT INTO outbox (organisation_id, exchange, routing_key, payload) "
                      "VALUES (%s, 'events', 'sale.completed', '{}') RETURNING id", (org_b,))
    delayed = one(conn, "INSERT INTO outbox (organisation_id, exchange, routing_key, payload, available_at) "
                        "VALUES (%s, 'jobs', 'accounting.sync', '{}', now() + interval '10 minutes') "
                        "RETURNING id", (org_a,))
    conn.commit()
    due_ids = [r[0] for r in q(conn, RELAY, (1000,))]
    conn.rollback()
    expect_value("relay skips a message delayed for a retry", False, delayed in due_ids)
    expect_value("relay picks up due messages from both shops", True,
                 due_a in due_ids and due_b in due_ids)

    # Two relays running at once must never take the same row.
    with psycopg.connect(DSN) as w1, psycopg.connect(DSN) as w2:
        for w in (w1, w2):
            w.execute("SET ROLE inventory_worker")
            w.commit()
        first = one(w1, RELAY, (1,))
        second = one(w2, RELAY, (1,))
        expect_value("two relays never lock the same outbox row (SKIP LOCKED)", True, first != second)
        w1.rollback()
        w2.rollback()

        visible = one(w1, "SELECT count(DISTINCT organisation_id) FROM outbox")
        expect_value("worker role, no shop set: sees every shop's outbox", 2, visible)
        expect_value("worker role, no shop set: sees no products", 0,
                     one(w1, "SELECT count(*) FROM products"))
        w1.rollback()
        check(w1, "worker role can mark any shop's message published",
              "UPDATE outbox SET published_at = now() WHERE id = %s", (due_b,))
        w1.commit()

    with conn.transaction():
        conn.execute("SET LOCAL ROLE inventory_app")
        conn.execute(SHOP, (str(org_a),))
        shops = {r[0] for r in q(conn, "SELECT DISTINCT organisation_id FROM outbox")}
    expect_value("API role sees only its own shop's outbox rows", {org_a}, shops)

    msg = uuid.uuid4()
    q(conn, "INSERT INTO inbox (consumer, message_id, organisation_id) VALUES ('accounting-sync', %s, %s)",
      (msg, org_a))
    conn.commit()
    check(conn, "inbox: same message twice for one consumer is rejected",
          "INSERT INTO inbox (consumer, message_id, organisation_id) VALUES ('accounting-sync', %s, %s)",
          (msg, org_a), expect="UniqueViolation")
    check(conn, "inbox: same message for a different consumer is allowed (pub/sub)",
          "INSERT INTO inbox (consumer, message_id, organisation_id) VALUES ('low-stock-alerts', %s, %s)",
          (msg, org_a))
    conn.commit()

    key_sql = ("INSERT INTO idempotency_keys (organisation_id, key, request_method, request_path, "
               "request_hash) VALUES (%s, %s, 'POST', '/api/v1/products', 'abc') "
               "ON CONFLICT DO NOTHING RETURNING key")
    with psycopg.connect(DSN) as c1, psycopg.connect(DSN) as c2:
        q(c1, key_sql, (org_a, "key-1"))                       # first request, not committed yet
        c2.execute("SET lock_timeout = '300ms'")
        c2.commit()
        try:
            q(c2, key_sql, (org_a, "key-1"))
            waited = "did not wait"
        except psycopg.errors.LockNotAvailable:
            waited = "waited"
        c2.rollback()
        expect_value("duplicate request waits while the first is still running", "waited", waited)
        q(c1, "UPDATE idempotency_keys SET response_status = 201, response_body = '{\"id\": 1}' "
              "WHERE organisation_id = %s AND key = 'key-1'", (org_a,))
        c1.commit()
        expect_value("after the first commits, the duplicate gets a conflict", None,
                     q(c2, key_sql, (org_a, "key-1")) or None)
        expect_value("...and can read the stored response", 201,
                     one(c2, "SELECT response_status FROM idempotency_keys "
                             "WHERE organisation_id = %s AND key = 'key-1'", (org_a,)))
        c2.rollback()
    check(conn, "same idempotency key in another shop is allowed",
          "INSERT INTO idempotency_keys (organisation_id, key, request_method, request_path, "
          "request_hash) VALUES (%s, 'key-1', 'POST', '/api/v1/products', 'abc')", (org_b,))
    conn.commit()

    # ------------------------------------------------------------------ accounting
    section("Accounting integration")
    conn_sql = ("INSERT INTO accounting_connections (organisation_id, provider, external_tenant_id, "
                "access_token_encrypted, refresh_token_encrypted, access_expires_at) "
                "VALUES (%s, %s, %s, %s, %s, now() + interval '1 hour') RETURNING id")
    check(conn, "active connection without tokens is rejected",
          "INSERT INTO accounting_connections (organisation_id, provider, external_tenant_id) "
          "VALUES (%s, 'xero', 't-1')", (org_a,), expect="CheckViolation")
    qb = one(conn, conn_sql, (org_a, "quickbooks", "realm-1", b"enc-a", b"enc-r"))
    conn.commit()
    check(conn, "second live QuickBooks connection for one shop is rejected", conn_sql,
          (org_a, "quickbooks", "realm-2", b"enc-a", b"enc-r"), expect="UniqueViolation")
    check(conn, "disconnecting without wiping the tokens is rejected",
          "UPDATE accounting_connections SET status = 'disconnected' WHERE id = %s", (qb,),
          expect="CheckViolation")
    check(conn, "Xero and QuickBooks can both be connected", conn_sql,
          (org_a, "xero", "tenant-1", b"enc-a", b"enc-r"))
    check(conn, "bad mapping key is rejected",
          "INSERT INTO accounting_mappings (organisation_id, connection_id, local_key, external_id) "
          "VALUES (%s, %s, 'VAT standard', '42')", (org_a, qb), expect="CheckViolation")
    check(conn, "mapping 'vat:standard' to a provider tax code is allowed",
          "INSERT INTO accounting_mappings (organisation_id, connection_id, local_key, external_id) "
          "VALUES (%s, %s, 'vat:standard', '42')", (org_a, qb))
    job = one(conn, "INSERT INTO accounting_sync_jobs (organisation_id, connection_id, kind, business_date) "
                    "VALUES (%s, %s, 'daily_sales', '2026-12-15') RETURNING id", (org_a, qb))
    conn.commit()
    check(conn, "the same day can't be queued twice",
          "INSERT INTO accounting_sync_jobs (organisation_id, connection_id, kind, business_date) "
          "VALUES (%s, %s, 'daily_sales', '2026-12-15')", (org_a, qb), expect="UniqueViolation")
    check(conn, "job marked succeeded without the provider's ID is rejected",
          "UPDATE accounting_sync_jobs SET status = 'succeeded' WHERE id = %s", (job,),
          expect="CheckViolation")
    check(conn, "job marked failed without an error message is rejected",
          "UPDATE accounting_sync_jobs SET status = 'failed' WHERE id = %s", (job,),
          expect="CheckViolation")
    check(conn, "job on another shop's connection is rejected",
          "INSERT INTO accounting_sync_jobs (organisation_id, connection_id, kind, business_date) "
          "VALUES (%s, %s, 'daily_sales', '2026-12-15')", (org_b, qb), expect="ForeignKeyViolation")
    expect_value("job ID fits QuickBooks' 50-character requestid", True, len(str(job)) <= 50)

    # Worker handles the job: shop comes from the message header, retry is a delayed outbox row.
    with psycopg.connect(DSN) as w:
        w.execute("SET ROLE inventory_worker")
        w.commit()
        with w.transaction():
            w.execute(SHOP, (str(org_a),))
            w.execute("INSERT INTO inbox (consumer, message_id, organisation_id) "
                      "VALUES ('accounting-sync', %s, %s)", (uuid.uuid4(), org_a))
            w.execute("UPDATE accounting_sync_jobs SET status = 'retrying', attempts = attempts + 1, "
                      "next_attempt_at = now() + interval '40 seconds', last_error = 'HTTP 503' "
                      "WHERE id = %s", (job,))
            w.execute("INSERT INTO outbox (organisation_id, exchange, routing_key, payload, available_at) "
                      "VALUES (%s, 'jobs', 'accounting.sync', jsonb_build_object('job_id', %s::text), "
                      "now() + interval '40 seconds')", (org_a, str(job)))
        with w.transaction():
            w.execute(SHOP, (str(org_a),))
            status = one(w, "SELECT status FROM accounting_sync_jobs WHERE id = %s", (job,))
            pending = one(w, "SELECT count(*) FROM outbox WHERE payload->>'job_id' = %s "
                             "AND available_at > now() AND published_at IS NULL", (str(job),))
        expect_value("worker marks the job 'retrying' and queues a delayed outbox message",
                     ("retrying", 1), (status, pending))
        with w.transaction():
            w.execute(SHOP, (str(org_b),))
            touched = q(w, "UPDATE accounting_sync_jobs SET last_error = 'x' WHERE id = %s RETURNING id",
                        (job,))
        expect_value("worker acting for shop B can't update shop A's job, even by ID", [], touched)

    with conn.transaction():
        conn.execute("SET LOCAL ROLE inventory_app")
        conn.execute(SHOP, (str(org_b),))
        seen = one(conn, "SELECT count(*) FROM accounting_connections")
    expect_value("shop B can't see shop A's accounting connections", 0, seen)

    # ------------------------------------------------------------------ RLS, original checks
    section("Row-level security (API role)")
    with conn.transaction():
        conn.execute("SET LOCAL ROLE inventory_app")
        n = one(conn, "SELECT count(*) FROM products")
    expect_value("no shop set: no rows visible", 0, n)
    with conn.transaction():
        conn.execute("SET LOCAL ROLE inventory_app")
        conn.execute(SHOP, (str(org_a),))
        orgs = {r[0] for r in q(conn, "SELECT organisation_id FROM products")}
    expect_value("shop A sees only its own products", {org_a}, orgs)
    check(conn, "shop A can't insert a row for shop B",
          "INSERT INTO products (organisation_id, sku, name) VALUES (%s, 'X', 'X')", (org_b,),
          setup=as_app(org_a), expect="InsufficientPrivilege")
    check(conn, "shop A can insert its own product (grants work)",
          "INSERT INTO products (organisation_id, sku, name) VALUES (%s, 'APP-1', 'Inserted by app role')",
          (org_a,), setup=as_app(org_a))
    check(conn, "shop A can insert a sale line (identity sequence usable)", LINE_SQL,
          (org_a, sale, prod_a, "manual", None, 2, 90, "standard", 2000, uuid.uuid4()),
          setup=as_app(org_a))
    with conn.transaction():
        conn.execute("SET LOCAL ROLE inventory_app")
        conn.execute(SHOP, (str(org_b),))
        n = one(conn, "SELECT count(*) FROM sale_lines")
    expect_value("shop B can't see shop A's sale lines", 0, n)

# ---------------------------------------------------------------------- report
tests = [r for r in results if r[0] is not None]
width = max(len(r[1]) for r in tests)
for passed, label, expect, outcome in results:
    if passed is None:
        print(f"\n{label}")
        continue
    print(f"  {'PASS' if passed else 'FAIL'}  {label:<{width}}  (expected {expect}, got {outcome})")
print(f"\n{sum(r[0] for r in tests)}/{len(tests)} passed")
