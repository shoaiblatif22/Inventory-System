-- Frozen PostgreSQL 18 DDL for revision 0002_schema_v2. Do not edit after release.
CREATE EXTENSION IF NOT EXISTS pg_trgm WITH SCHEMA public;

CREATE TABLE public.organisations (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE public.products (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    organisation_id uuid NOT NULL REFERENCES public.organisations (id),
    sku text NOT NULL,
    name text NOT NULL,
    price_pence integer CHECK (price_pence >= 0),
    vat_rate_code text NOT NULL DEFAULT 'standard'
        CHECK (vat_rate_code IN ('standard', 'reduced', 'zero', 'exempt')),
    quantity_on_hand integer NOT NULL DEFAULT 0,
    tracks_stock boolean NOT NULL DEFAULT true,
    needs_setup boolean NOT NULL DEFAULT false,
    attributes jsonb NOT NULL DEFAULT '{}'::jsonb,
    archived_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (organisation_id, id),
    UNIQUE (organisation_id, sku)
);
CREATE INDEX products_name_trgm ON public.products USING gin (name public.gin_trgm_ops);
CREATE INDEX products_sku_trgm ON public.products USING gin (sku public.gin_trgm_ops);

CREATE TABLE public.product_identifiers (
    organisation_id uuid NOT NULL,
    value text NOT NULL,
    product_id uuid NOT NULL,
    kind text NOT NULL CHECK (kind IN ('gtin', 'internal', 'supplier')),
    units_per_scan integer NOT NULL DEFAULT 1 CHECK (units_per_scan > 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (organisation_id, value),
    FOREIGN KEY (organisation_id, product_id)
        REFERENCES public.products (organisation_id, id) ON DELETE CASCADE
);
CREATE INDEX product_identifiers_product ON public.product_identifiers (organisation_id, product_id);

CREATE TABLE public.quick_keys (
    organisation_id uuid NOT NULL,
    position integer NOT NULL CHECK (position >= 0),
    product_id uuid NOT NULL,
    PRIMARY KEY (organisation_id, position),
    UNIQUE (organisation_id, product_id),
    FOREIGN KEY (organisation_id, product_id)
        REFERENCES public.products (organisation_id, id) ON DELETE CASCADE
);

CREATE TABLE public.sales (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    organisation_id uuid NOT NULL REFERENCES public.organisations (id),
    status text NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'completed', 'cancelled')),
    opened_at timestamptz NOT NULL DEFAULT now(),
    closed_at timestamptz,
    UNIQUE (organisation_id, id),
    CHECK ((status = 'open') = (closed_at IS NULL))
);

CREATE TABLE public.sale_lines (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    organisation_id uuid NOT NULL,
    sale_id uuid NOT NULL,
    product_id uuid,
    source text NOT NULL CHECK (source IN ('scan', 'manual', 'unlisted')),
    description text,
    quantity integer NOT NULL CHECK (quantity > 0),
    unit_price_pence integer NOT NULL CHECK (unit_price_pence >= 0),
    vat_rate_code text NOT NULL CHECK (vat_rate_code IN ('standard', 'reduced', 'zero', 'exempt')),
    vat_rate_bp integer NOT NULL CHECK (vat_rate_bp BETWEEN 0 AND 10000),
    entry_id uuid NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (organisation_id, id),
    UNIQUE (organisation_id, entry_id),
    FOREIGN KEY (organisation_id, sale_id) REFERENCES public.sales (organisation_id, id),
    FOREIGN KEY (organisation_id, product_id) REFERENCES public.products (organisation_id, id),
    CHECK (source = 'unlisted' OR product_id IS NOT NULL),
    CHECK (source <> 'unlisted' OR description IS NOT NULL),
    CHECK ((vat_rate_code IN ('zero', 'exempt')) = (vat_rate_bp = 0))
);
CREATE INDEX sale_lines_sale ON public.sale_lines (organisation_id, sale_id);
CREATE INDEX sale_lines_product ON public.sale_lines (organisation_id, product_id);

CREATE TABLE public.stock_takes (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    organisation_id uuid NOT NULL REFERENCES public.organisations (id),
    status text NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'completed', 'cancelled')),
    started_at timestamptz NOT NULL DEFAULT now(),
    closed_at timestamptz,
    UNIQUE (organisation_id, id),
    CHECK ((status = 'open') = (closed_at IS NULL))
);

CREATE TABLE public.stock_take_counts (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    organisation_id uuid NOT NULL,
    stock_take_id uuid NOT NULL,
    product_id uuid NOT NULL,
    source text NOT NULL CHECK (source IN ('scan', 'manual')),
    quantity integer NOT NULL CHECK (quantity >= 0),
    entry_id uuid NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (organisation_id, entry_id),
    FOREIGN KEY (organisation_id, stock_take_id)
        REFERENCES public.stock_takes (organisation_id, id),
    FOREIGN KEY (organisation_id, product_id) REFERENCES public.products (organisation_id, id),
    CHECK (source = 'manual' OR quantity > 0)
);
CREATE INDEX stock_take_counts_take
    ON public.stock_take_counts (organisation_id, stock_take_id, product_id);

CREATE TABLE public.stock_movements (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    organisation_id uuid NOT NULL,
    product_id uuid NOT NULL,
    change_qty integer NOT NULL CHECK (change_qty <> 0),
    movement_type text NOT NULL CHECK (movement_type IN
        ('receipt', 'sale', 'sale_reversal', 'count', 'adjustment')),
    sale_line_id bigint,
    stock_take_id uuid,
    note text,
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (organisation_id, product_id) REFERENCES public.products (organisation_id, id),
    FOREIGN KEY (organisation_id, sale_line_id) REFERENCES public.sale_lines (organisation_id, id),
    FOREIGN KEY (organisation_id, stock_take_id)
        REFERENCES public.stock_takes (organisation_id, id),
    UNIQUE (sale_line_id, movement_type),
    UNIQUE (stock_take_id, product_id),
    CHECK (
        (movement_type IN ('receipt', 'sale_reversal') AND change_qty > 0) OR
        (movement_type = 'sale' AND change_qty < 0) OR
        movement_type IN ('count', 'adjustment')
    ),
    CHECK ((movement_type IN ('sale', 'sale_reversal')) = (sale_line_id IS NOT NULL)),
    CHECK ((movement_type = 'count') = (stock_take_id IS NOT NULL))
);
CREATE INDEX stock_movements_product
    ON public.stock_movements (organisation_id, product_id, created_at);

CREATE TABLE public.idempotency_keys (
    organisation_id uuid NOT NULL REFERENCES public.organisations (id),
    key text NOT NULL CHECK (length(key) BETWEEN 1 AND 255),
    request_method text NOT NULL,
    request_path text NOT NULL,
    request_hash text NOT NULL,
    response_status integer,
    response_body jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL DEFAULT now() + interval '24 hours',
    PRIMARY KEY (organisation_id, key)
);
CREATE INDEX idempotency_keys_expiry ON public.idempotency_keys (expires_at);

CREATE TABLE public.outbox (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    message_id uuid NOT NULL UNIQUE DEFAULT gen_random_uuid(),
    organisation_id uuid NOT NULL REFERENCES public.organisations (id),
    exchange text NOT NULL,
    routing_key text NOT NULL,
    payload jsonb NOT NULL,
    correlation_id uuid,
    available_at timestamptz NOT NULL DEFAULT now(),
    published_at timestamptz,
    publish_attempts integer NOT NULL DEFAULT 0 CHECK (publish_attempts >= 0),
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX outbox_due ON public.outbox (available_at, id) WHERE published_at IS NULL;

CREATE TABLE public.inbox (
    consumer text NOT NULL,
    message_id uuid NOT NULL,
    organisation_id uuid NOT NULL REFERENCES public.organisations (id),
    processed_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (consumer, message_id)
);
CREATE INDEX inbox_processed ON public.inbox (processed_at);

CREATE TABLE public.accounting_connections (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    organisation_id uuid NOT NULL REFERENCES public.organisations (id),
    provider text NOT NULL CHECK (provider IN ('quickbooks', 'xero')),
    external_tenant_id text NOT NULL,
    access_token_encrypted bytea,
    refresh_token_encrypted bytea,
    access_expires_at timestamptz,
    refresh_expires_at timestamptz,
    status text NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'needs_reconnect', 'disconnected')),
    connected_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (organisation_id, id),
    CHECK (status <> 'active' OR (access_token_encrypted IS NOT NULL
                                  AND refresh_token_encrypted IS NOT NULL
                                  AND access_expires_at IS NOT NULL)),
    CHECK (status <> 'disconnected' OR (access_token_encrypted IS NULL
                                        AND refresh_token_encrypted IS NULL))
);
CREATE UNIQUE INDEX accounting_connections_one_live
    ON public.accounting_connections (organisation_id, provider) WHERE status <> 'disconnected';

CREATE TABLE public.accounting_mappings (
    organisation_id uuid NOT NULL,
    connection_id uuid NOT NULL,
    local_key text NOT NULL CHECK (local_key ~ '^(income|vat|payment):[a-z_]+$'),
    external_id text NOT NULL,
    external_name text,
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (organisation_id, connection_id, local_key),
    FOREIGN KEY (organisation_id, connection_id)
        REFERENCES public.accounting_connections (organisation_id, id) ON DELETE CASCADE
);

CREATE TABLE public.accounting_sync_jobs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    organisation_id uuid NOT NULL,
    connection_id uuid NOT NULL,
    kind text NOT NULL CHECK (kind IN ('daily_sales')),
    business_date date NOT NULL,
    status text NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'in_progress', 'retrying', 'succeeded', 'failed')),
    attempts integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    next_attempt_at timestamptz,
    last_error text,
    external_id text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (organisation_id, connection_id, kind, business_date),
    FOREIGN KEY (organisation_id, connection_id)
        REFERENCES public.accounting_connections (organisation_id, id),
    CHECK ((status = 'succeeded') = (external_id IS NOT NULL)),
    CHECK (status <> 'retrying' OR next_attempt_at IS NOT NULL),
    CHECK (status <> 'failed' OR last_error IS NOT NULL)
);
CREATE INDEX accounting_sync_jobs_status ON public.accounting_sync_jobs (organisation_id, status);

-- Grant only on application objects, not on Alembic's version table.
GRANT USAGE ON SCHEMA public TO inventory_app, inventory_worker;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.organisations TO inventory_app, inventory_worker;
GRANT USAGE ON SEQUENCE public.sale_lines_id_seq, public.stock_take_counts_id_seq,
    public.stock_movements_id_seq, public.outbox_id_seq TO inventory_app, inventory_worker;

CREATE FUNCTION public.current_organisation_id() RETURNS uuid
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
        EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format(
            'CREATE POLICY tenant_isolation ON public.%I '
            'USING (organisation_id = public.current_organisation_id()) '
            'WITH CHECK (organisation_id = public.current_organisation_id())', t);
        EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON public.%I '
                       'TO inventory_app, inventory_worker', t);
    END LOOP;
END $$;

ALTER TABLE public.organisations ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON public.organisations
    USING (id = public.current_organisation_id());

CREATE POLICY outbox_relay ON public.outbox TO inventory_worker
    USING (true) WITH CHECK (true);
