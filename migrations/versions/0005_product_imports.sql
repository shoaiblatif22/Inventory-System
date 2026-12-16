-- CSV product imports: the uploaded file, its progress and the rows it rejected.
CREATE TABLE public.product_imports (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    organisation_id uuid NOT NULL REFERENCES public.organisations (id),
    status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'done', 'failed')),
    source text NOT NULL,
    created_count integer NOT NULL DEFAULT 0 CHECK (created_count >= 0),
    updated_count integer NOT NULL DEFAULT 0 CHECK (updated_count >= 0),
    unchanged_count integer NOT NULL DEFAULT 0 CHECK (unchanged_count >= 0),
    rejected jsonb NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(rejected) = 'array'),
    error text,
    created_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz,
    CHECK ((status = 'pending') = (finished_at IS NULL)),
    CHECK ((status = 'failed') = (error IS NOT NULL))
);
CREATE INDEX product_imports_shop ON public.product_imports (organisation_id, created_at);

ALTER TABLE public.product_imports ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON public.product_imports
    USING (organisation_id = public.current_organisation_id())
    WITH CHECK (organisation_id = public.current_organisation_id());
GRANT SELECT, INSERT, UPDATE, DELETE ON public.product_imports TO inventory_app, inventory_worker;
