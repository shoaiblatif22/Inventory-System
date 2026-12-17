-- Catalogue database: shops, products, barcodes and CSV imports.
-- Frozen DDL for revision 0001_baseline. Do not edit after release; add a new revision.
CREATE EXTENSION IF NOT EXISTS pg_trgm WITH SCHEMA public;

CREATE FUNCTION public.current_organisation_id() RETURNS uuid
LANGUAGE sql STABLE
AS $$ SELECT NULLIF(current_setting('app.organisation_id', true), '')::uuid $$;

CREATE TABLE public.organisations (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE public.products (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    organisation_id uuid NOT NULL REFERENCES public.organisations (id),
    sku text NOT NULL CHECK (sku <> ''),
    name text NOT NULL CHECK (name <> ''),
    price_pence integer CHECK (price_pence >= 0),
    vat_rate_code text NOT NULL DEFAULT 'standard'
        CHECK (vat_rate_code IN ('standard', 'reduced', 'zero', 'exempt')),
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

CREATE TABLE public.product_imports (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    organisation_id uuid NOT NULL REFERENCES public.organisations (id),
    created_count integer NOT NULL DEFAULT 0 CHECK (created_count >= 0),
    updated_count integer NOT NULL DEFAULT 0 CHECK (updated_count >= 0),
    unchanged_count integer NOT NULL DEFAULT 0 CHECK (unchanged_count >= 0),
    rejected jsonb NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(rejected) = 'array'),
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX product_imports_shop ON public.product_imports (organisation_id, created_at);

-- Row-level security: a request sees only the shop in app.organisation_id.
GRANT USAGE ON SCHEMA public TO inventory_app;

ALTER TABLE public.organisations ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON public.organisations
    USING (id = public.current_organisation_id());
GRANT SELECT ON public.organisations TO inventory_app;

DO $$
DECLARE
    t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['products', 'product_identifiers', 'product_imports']
    LOOP
        EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format(
            'CREATE POLICY tenant_isolation ON public.%I '
            'USING (organisation_id = public.current_organisation_id()) '
            'WITH CHECK (organisation_id = public.current_organisation_id())', t);
        EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON public.%I TO inventory_app', t);
    END LOOP;
END $$;
