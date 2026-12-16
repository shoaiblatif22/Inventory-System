-- Inventory system schema
-- Target: PostgreSQL 18 (official postgres:18 image locally, Amazon RDS for
-- PostgreSQL 18 in AWS). Uses nothing newer than PostgreSQL 13.
--
-- Multi-tenant from day one: every table carries organisation_id, and every
-- foreign key includes it, so a row can only point at rows from the same shop.
-- In the app, split this file into Alembic migrations.

CREATE EXTENSION IF NOT EXISTS pg_trgm;  -- fuzzy search on product name and SKU

-- ---------------------------------------------------------------------------
-- Tenancy
-- ---------------------------------------------------------------------------
CREATE TABLE organisations (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name        text NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------------------
-- Catalogue
-- ---------------------------------------------------------------------------
CREATE TABLE products (
    id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    organisation_id   uuid NOT NULL REFERENCES organisations (id),
    sku               text NOT NULL,
    name              text NOT NULL,
    price_pence       integer CHECK (price_pence >= 0),   -- money as integer pence, VAT included
    vat_rate_code     text NOT NULL DEFAULT 'standard'
                      CHECK (vat_rate_code IN ('standard', 'reduced', 'zero', 'exempt')),
    -- Cache of SUM(stock_movements.change_qty). Allowed to go negative: the
    -- till never refuses an item the customer is holding; negative stock
    -- flags the product for a recount instead.
    quantity_on_hand  integer NOT NULL DEFAULT 0,
    tracks_stock      boolean NOT NULL DEFAULT true,       -- false for services
    needs_setup       boolean NOT NULL DEFAULT false,      -- created from an unlisted till line
    attributes        jsonb NOT NULL DEFAULT '{}'::jsonb,  -- size, colour, etc.
    archived_at       timestamptz,
    created_at        timestamptz NOT NULL DEFAULT now(),
    updated_at        timestamptz NOT NULL DEFAULT now(),
    UNIQUE (organisation_id, id),   -- target for tenant-safe foreign keys
    UNIQUE (organisation_id, sku)
);
CREATE INDEX products_name_trgm ON products USING gin (name gin_trgm_ops);
CREATE INDEX products_sku_trgm  ON products USING gin (sku gin_trgm_ops);

-- Barcodes and internal codes. Unique per shop, not globally: two shops can
-- both stock an item with the same manufacturer barcode.
CREATE TABLE product_identifiers (
    organisation_id  uuid NOT NULL,
    value            text NOT NULL,
    product_id       uuid NOT NULL,
    kind             text NOT NULL CHECK (kind IN ('gtin', 'internal', 'supplier')),
    units_per_scan   integer NOT NULL DEFAULT 1 CHECK (units_per_scan > 0),  -- 12 for a case
    created_at       timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (organisation_id, value),
    FOREIGN KEY (organisation_id, product_id)
        REFERENCES products (organisation_id, id) ON DELETE CASCADE
);
CREATE INDEX product_identifiers_product ON product_identifiers (organisation_id, product_id);

-- No-barcode feature: tiles on the till screen.
CREATE TABLE quick_keys (
    organisation_id  uuid NOT NULL,
    position         integer NOT NULL CHECK (position >= 0),
    product_id       uuid NOT NULL,
    PRIMARY KEY (organisation_id, position),
    UNIQUE (organisation_id, product_id),
    FOREIGN KEY (organisation_id, product_id)
        REFERENCES products (organisation_id, id) ON DELETE CASCADE
);

-- ---------------------------------------------------------------------------
-- Till (mode 2)
-- ---------------------------------------------------------------------------
CREATE TABLE sales (
    id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    organisation_id  uuid NOT NULL REFERENCES organisations (id),
    status           text NOT NULL DEFAULT 'open'
                     CHECK (status IN ('open', 'completed', 'cancelled')),
    opened_at        timestamptz NOT NULL DEFAULT now(),
    closed_at        timestamptz,
    UNIQUE (organisation_id, id),
    CHECK ((status = 'open') = (closed_at IS NULL))
);

-- Every line on a receipt: scanned, picked manually, or unlisted. Revenue
-- reporting reads this table; stock reads stock_movements.
CREATE TABLE sale_lines (
    id                bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    organisation_id   uuid NOT NULL,
    sale_id           uuid NOT NULL,
    product_id        uuid,               -- NULL for an unlisted item
    source            text NOT NULL CHECK (source IN ('scan', 'manual', 'unlisted')),
    description       text,               -- what the cashier typed for an unlisted item
    quantity          integer NOT NULL CHECK (quantity > 0),
    unit_price_pence  integer NOT NULL CHECK (unit_price_pence >= 0),  -- price at time of sale, VAT included
    -- VAT as it applied at the time of sale; rates can change later.
    vat_rate_code     text NOT NULL CHECK (vat_rate_code IN ('standard', 'reduced', 'zero', 'exempt')),
    vat_rate_bp       integer NOT NULL CHECK (vat_rate_bp BETWEEN 0 AND 10000),  -- basis points: 2000 = 20%
    entry_id          uuid NOT NULL,      -- scan_id / entry_id sent by the client
    created_at        timestamptz NOT NULL DEFAULT now(),
    UNIQUE (organisation_id, id),
    UNIQUE (organisation_id, entry_id),   -- a retried request can't add a line twice
    FOREIGN KEY (organisation_id, sale_id) REFERENCES sales (organisation_id, id),
    FOREIGN KEY (organisation_id, product_id) REFERENCES products (organisation_id, id),
    CHECK (source = 'unlisted' OR product_id IS NOT NULL),
    CHECK (source <> 'unlisted' OR description IS NOT NULL),
    CHECK ((vat_rate_code IN ('zero', 'exempt')) = (vat_rate_bp = 0))
);
CREATE INDEX sale_lines_sale    ON sale_lines (organisation_id, sale_id);
CREATE INDEX sale_lines_product ON sale_lines (organisation_id, product_id);

-- ---------------------------------------------------------------------------
-- Stock take (mode 1)
-- ---------------------------------------------------------------------------
CREATE TABLE stock_takes (
    id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    organisation_id  uuid NOT NULL REFERENCES organisations (id),
    status           text NOT NULL DEFAULT 'open'
                     CHECK (status IN ('open', 'completed', 'cancelled')),
    started_at       timestamptz NOT NULL DEFAULT now(),
    closed_at        timestamptz,
    UNIQUE (organisation_id, id),
    CHECK ((status = 'open') = (closed_at IS NULL))
);

-- What was counted during a stock take. Completing it sums these per product.
CREATE TABLE stock_take_counts (
    id               bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    organisation_id  uuid NOT NULL,
    stock_take_id    uuid NOT NULL,
    product_id       uuid NOT NULL,
    source           text NOT NULL CHECK (source IN ('scan', 'manual')),
    quantity         integer NOT NULL CHECK (quantity >= 0),
    entry_id         uuid NOT NULL,
    created_at       timestamptz NOT NULL DEFAULT now(),
    UNIQUE (organisation_id, entry_id),
    FOREIGN KEY (organisation_id, stock_take_id) REFERENCES stock_takes (organisation_id, id),
    FOREIGN KEY (organisation_id, product_id) REFERENCES products (organisation_id, id),
    -- A manual 0 records "checked, none left"; a scan always counts something.
    CHECK (source = 'manual' OR quantity > 0)
);
CREATE INDEX stock_take_counts_take ON stock_take_counts (organisation_id, stock_take_id, product_id);

-- ---------------------------------------------------------------------------
-- Ledger: every change to stock, append-only
-- ---------------------------------------------------------------------------
CREATE TABLE stock_movements (
    id               bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    organisation_id  uuid NOT NULL,
    product_id       uuid NOT NULL,
    change_qty       integer NOT NULL CHECK (change_qty <> 0),
    movement_type    text NOT NULL CHECK (movement_type IN
                     ('receipt', 'sale', 'sale_reversal', 'count', 'adjustment')),
    sale_line_id     bigint,
    stock_take_id    uuid,
    note             text,
    created_at       timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (organisation_id, product_id) REFERENCES products (organisation_id, id),
    FOREIGN KEY (organisation_id, sale_line_id) REFERENCES sale_lines (organisation_id, id),
    FOREIGN KEY (organisation_id, stock_take_id) REFERENCES stock_takes (organisation_id, id),
    UNIQUE (sale_line_id, movement_type),   -- one sale and at most one reversal per line
    UNIQUE (stock_take_id, product_id),     -- one count adjustment per product per stock take
    CHECK (
        (movement_type IN ('receipt', 'sale_reversal') AND change_qty > 0) OR
        (movement_type = 'sale' AND change_qty < 0) OR
        movement_type IN ('count', 'adjustment')
    ),
    CHECK ((movement_type IN ('sale', 'sale_reversal')) = (sale_line_id IS NOT NULL)),
    CHECK ((movement_type = 'count') = (stock_take_id IS NOT NULL))
);
CREATE INDEX stock_movements_product ON stock_movements (organisation_id, product_id, created_at);

-- ---------------------------------------------------------------------------
-- Platform: reliability (no business rules live here)
-- ---------------------------------------------------------------------------

-- Repeated POSTs with the same Idempotency-Key return the stored response.
-- The API inserts the key first, does the work, then stores the response, all
-- in ONE transaction: a duplicate arriving mid-request waits on the primary
-- key until the first commits, then sees the finished response.
CREATE TABLE idempotency_keys (
    organisation_id  uuid NOT NULL REFERENCES organisations (id),
    key              text NOT NULL CHECK (length(key) BETWEEN 1 AND 255),
    request_method   text NOT NULL,
    request_path     text NOT NULL,
    request_hash     text NOT NULL,     -- SHA-256 of the body; same key + different body = 422
    response_status  integer,           -- set before the same transaction commits
    response_body    jsonb,
    created_at       timestamptz NOT NULL DEFAULT now(),
    expires_at       timestamptz NOT NULL DEFAULT now() + interval '24 hours',
    PRIMARY KEY (organisation_id, key)
);
CREATE INDEX idempotency_keys_expiry ON idempotency_keys (expires_at);  -- nightly cleanup

-- Transactional outbox: written in the same transaction as the business change.
-- The relay publishes due rows to RabbitMQ with publisher confirms, then sets
-- published_at. Delivery is at-least-once, so every consumer must dedupe.
--   SELECT ... WHERE published_at IS NULL AND available_at <= now()
--   ORDER BY available_at, id LIMIT 100 FOR UPDATE SKIP LOCKED;
CREATE TABLE outbox (
    id               bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    message_id       uuid NOT NULL UNIQUE DEFAULT gen_random_uuid(),  -- AMQP message_id
    organisation_id  uuid NOT NULL REFERENCES organisations (id),     -- sent as a header
    exchange         text NOT NULL,     -- 'events' (topic, pub/sub) or 'jobs' (work queues)
    routing_key      text NOT NULL,     -- e.g. 'sale.completed', 'accounting.sync'
    payload          jsonb NOT NULL,
    correlation_id   uuid,              -- traces the request that caused it
    available_at     timestamptz NOT NULL DEFAULT now(),  -- future time = delayed retry
    published_at     timestamptz,
    publish_attempts integer NOT NULL DEFAULT 0 CHECK (publish_attempts >= 0),
    created_at       timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX outbox_due ON outbox (available_at, id) WHERE published_at IS NULL;

-- Idempotent consumers: insert (consumer, message_id) in the same transaction as
-- the work. A conflict means this consumer already handled the message. Keyed by
-- consumer because one published event fans out to several queues.
CREATE TABLE inbox (
    consumer         text NOT NULL,
    message_id       uuid NOT NULL,
    organisation_id  uuid NOT NULL REFERENCES organisations (id),
    processed_at     timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (consumer, message_id)
);
CREATE INDEX inbox_processed ON inbox (processed_at);  -- prune after a few weeks

-- ---------------------------------------------------------------------------
-- Integrations: accounting (QuickBooks, Xero)
-- ---------------------------------------------------------------------------

-- Tokens are encrypted by the app (key held in AWS Secrets Manager / KMS),
-- never with a key stored in the database. Disconnecting wipes them.
CREATE TABLE accounting_connections (
    id                       uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    organisation_id          uuid NOT NULL REFERENCES organisations (id),
    provider                 text NOT NULL CHECK (provider IN ('quickbooks', 'xero')),
    external_tenant_id       text NOT NULL,   -- QuickBooks realm ID or Xero tenant ID
    access_token_encrypted   bytea,
    refresh_token_encrypted  bytea,
    access_expires_at        timestamptz,
    refresh_expires_at       timestamptz,     -- QuickBooks caps refresh tokens at 5 years
    status                   text NOT NULL DEFAULT 'active'
                             CHECK (status IN ('active', 'needs_reconnect', 'disconnected')),
    connected_at             timestamptz NOT NULL DEFAULT now(),
    updated_at               timestamptz NOT NULL DEFAULT now(),
    UNIQUE (organisation_id, id),
    CHECK (status <> 'active' OR (access_token_encrypted IS NOT NULL
                                  AND refresh_token_encrypted IS NOT NULL
                                  AND access_expires_at IS NOT NULL)),
    CHECK (status <> 'disconnected' OR (access_token_encrypted IS NULL
                                        AND refresh_token_encrypted IS NULL))
);
-- One live connection per provider per shop. Reconnecting creates a new row, so
-- old sync jobs keep their history and the new company starts with fresh mappings.
CREATE UNIQUE INDEX accounting_connections_one_live
    ON accounting_connections (organisation_id, provider) WHERE status <> 'disconnected';

-- Choices made at setup: which income account, VAT codes and payment accounts to use.
CREATE TABLE accounting_mappings (
    organisation_id  uuid NOT NULL,
    connection_id    uuid NOT NULL,
    local_key        text NOT NULL CHECK (local_key ~ '^(income|vat|payment):[a-z_]+$'),
    external_id      text NOT NULL,
    external_name    text,             -- shown on the settings screen
    updated_at       timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (organisation_id, connection_id, local_key),
    FOREIGN KEY (organisation_id, connection_id)
        REFERENCES accounting_connections (organisation_id, id) ON DELETE CASCADE
);

-- One row per thing to post. The job id doubles as the provider idempotency key
-- (36 characters: fits QuickBooks' 50-character requestid and Xero's 128).
CREATE TABLE accounting_sync_jobs (
    id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    organisation_id  uuid NOT NULL,
    connection_id    uuid NOT NULL,
    kind             text NOT NULL CHECK (kind IN ('daily_sales')),
    business_date    date NOT NULL,
    status           text NOT NULL DEFAULT 'pending'
                     CHECK (status IN ('pending', 'in_progress', 'retrying', 'succeeded', 'failed')),
    attempts         integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    next_attempt_at  timestamptz,
    last_error       text,
    external_id      text,             -- the provider's ID once posted
    created_at       timestamptz NOT NULL DEFAULT now(),
    updated_at       timestamptz NOT NULL DEFAULT now(),
    UNIQUE (organisation_id, connection_id, kind, business_date),  -- a day can't be queued twice
    FOREIGN KEY (organisation_id, connection_id)
        REFERENCES accounting_connections (organisation_id, id),
    CHECK ((status = 'succeeded') = (external_id IS NOT NULL)),
    CHECK (status <> 'retrying' OR next_attempt_at IS NOT NULL),
    CHECK (status <> 'failed' OR last_error IS NOT NULL)
);
CREATE INDEX accounting_sync_jobs_status ON accounting_sync_jobs (organisation_id, status);

-- ---------------------------------------------------------------------------
-- Row-level security
-- The API connects as a login role that is a member of inventory_app and does
-- NOT own the tables (owners and the RDS master user should not be used by
-- the app). At the start of each transaction it sets the shop:
--     SELECT set_config('app.organisation_id', '<uuid>', true);
-- With no shop set, queries return no rows and inserts are rejected.
--   CREATE ROLE inventory_api LOGIN PASSWORD '...' IN ROLE inventory_app;
--
-- The worker and outbox relay use inventory_worker. It obeys the same per-shop
-- rules, plus one extra policy: it can read and update every shop's outbox rows
-- so the relay can publish them. Before handling a message it sets
-- app.organisation_id from the message's organisation header.
--   CREATE ROLE inventory_worker_login LOGIN PASSWORD '...' IN ROLE inventory_worker;
-- ---------------------------------------------------------------------------
CREATE ROLE inventory_app NOLOGIN;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO inventory_app;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO inventory_app;

CREATE ROLE inventory_worker NOLOGIN;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO inventory_worker;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO inventory_worker;

CREATE FUNCTION current_organisation_id() RETURNS uuid
LANGUAGE sql STABLE
AS $$ SELECT NULLIF(current_setting('app.organisation_id', true), '')::uuid $$;

DO $$
DECLARE
    t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['products', 'product_identifiers', 'quick_keys', 'sales',
                             'sale_lines', 'stock_takes', 'stock_take_counts',
                             'stock_movements', 'idempotency_keys', 'outbox', 'inbox',
                             'accounting_connections', 'accounting_mappings',
                             'accounting_sync_jobs']
    LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format(
            'CREATE POLICY tenant_isolation ON %I '
            'USING (organisation_id = current_organisation_id()) '
            'WITH CHECK (organisation_id = current_organisation_id())', t);
    END LOOP;
END $$;

ALTER TABLE organisations ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON organisations
    USING (id = current_organisation_id());

-- The relay publishes for every shop, so the worker role may see all outbox rows.
-- Policies are permissive and combine with OR, so this adds to the per-shop rule
-- for inventory_worker only; the API role still sees just its own shop's rows.
CREATE POLICY outbox_relay ON outbox TO inventory_worker
    USING (true) WITH CHECK (true);
