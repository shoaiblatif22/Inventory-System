-- Stock database V7: sale lines. Each scan adds one line with the price and VAT rate as charged,
-- so a later price change doesn't alter past sales. Stock doesn't change until the sale
-- completes (ADR 0006). scan_id is unique per sale, so a retried scan adds one line.
-- Never edit it once released: add V8__description.sql instead.
CREATE TABLE public.sale_lines (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    organisation_id uuid NOT NULL DEFAULT public.current_organisation_id(),
    sale_id uuid NOT NULL,
    scan_id uuid NOT NULL,
    sku text NOT NULL CHECK (sku <> ''),
    name text NOT NULL,
    units integer NOT NULL CHECK (units > 0),
    unit_price_pence integer NOT NULL CHECK (unit_price_pence >= 0),
    vat_rate text NOT NULL CHECK (vat_rate IN ('standard', 'reduced', 'zero', 'exempt')),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (sale_id, scan_id),
    FOREIGN KEY (organisation_id, sale_id) REFERENCES public.sales (organisation_id, id)
);

ALTER TABLE public.sale_lines ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON public.sale_lines
    USING (organisation_id = public.current_organisation_id())
    WITH CHECK (organisation_id = public.current_organisation_id());
GRANT SELECT, INSERT ON public.sale_lines TO inventory_app;
