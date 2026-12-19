-- Stock database V6: till sales. A sale lives in the stock database so that its lines and the
-- stock they take out can be written in one transaction.
-- Never edit it once released: add V7__description.sql instead.
CREATE TABLE public.sales (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    organisation_id uuid NOT NULL DEFAULT public.current_organisation_id(),
    status text NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'completed', 'cancelled')),
    opened_at timestamptz NOT NULL DEFAULT now(),
    closed_at timestamptz,
    CHECK ((status = 'open') = (closed_at IS NULL)),
    UNIQUE (organisation_id, id)
);
CREATE INDEX sales_closed_at ON public.sales (organisation_id, closed_at);

ALTER TABLE public.sales ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON public.sales
    USING (organisation_id = public.current_organisation_id())
    WITH CHECK (organisation_id = public.current_organisation_id());
GRANT SELECT, INSERT, UPDATE ON public.sales TO inventory_app;
