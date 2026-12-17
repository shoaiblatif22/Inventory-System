-- Stock database: how many units of each product a shop holds.
-- Products live in the catalogue database, so rows are keyed by SKU with no foreign key.
-- A product with no row here has never been stocked and holds zero units.
-- Frozen DDL for revision 0001_baseline. Do not edit after release; add a new revision.
CREATE FUNCTION public.current_organisation_id() RETURNS uuid
LANGUAGE sql STABLE
AS $$ SELECT NULLIF(current_setting('app.organisation_id', true), '')::uuid $$;

CREATE TABLE public.stock_levels (
    organisation_id uuid NOT NULL DEFAULT public.current_organisation_id(),
    sku text NOT NULL CHECK (sku <> ''),
    quantity_on_hand integer NOT NULL DEFAULT 0 CHECK (quantity_on_hand >= 0),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (organisation_id, sku)
);

GRANT USAGE ON SCHEMA public TO inventory_app;
ALTER TABLE public.stock_levels ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON public.stock_levels
    USING (organisation_id = public.current_organisation_id())
    WITH CHECK (organisation_id = public.current_organisation_id());
GRANT SELECT, INSERT, UPDATE, DELETE ON public.stock_levels TO inventory_app;
