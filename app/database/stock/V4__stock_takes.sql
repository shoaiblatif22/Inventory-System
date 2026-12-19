-- Stock database V4: stock takes. Scans add to a per-product count; nothing changes stock
-- until a stock take is completed. Each scan is stored by its client-generated scan_id, so a
-- retried scan is counted once and its original response can be returned.
-- Never edit it once released: add V5__description.sql instead.
CREATE TABLE public.stock_takes (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    organisation_id uuid NOT NULL DEFAULT public.current_organisation_id(),
    status text NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'completed', 'cancelled')),
    started_at timestamptz NOT NULL DEFAULT now(),
    ended_at timestamptz,
    CHECK ((status = 'open') = (ended_at IS NULL)),
    UNIQUE (organisation_id, id)
);
-- At most one open stock take per shop.
CREATE UNIQUE INDEX stock_takes_one_open_per_shop
    ON public.stock_takes (organisation_id) WHERE status = 'open';

CREATE TABLE public.stock_take_counts (
    organisation_id uuid NOT NULL DEFAULT public.current_organisation_id(),
    stock_take_id uuid NOT NULL,
    sku text NOT NULL CHECK (sku <> ''),
    counted integer NOT NULL CHECK (counted >= 0),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (stock_take_id, sku),
    FOREIGN KEY (organisation_id, stock_take_id)
        REFERENCES public.stock_takes (organisation_id, id)
);

CREATE TABLE public.stock_take_scans (
    organisation_id uuid NOT NULL DEFAULT public.current_organisation_id(),
    stock_take_id uuid NOT NULL,
    scan_id uuid NOT NULL,
    sku text NOT NULL,
    units integer NOT NULL CHECK (units > 0),
    counted integer NOT NULL CHECK (counted > 0),
    scanned_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (stock_take_id, scan_id),
    FOREIGN KEY (stock_take_id, sku) REFERENCES public.stock_take_counts (stock_take_id, sku)
);

ALTER TABLE public.stock_takes ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.stock_take_counts ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.stock_take_scans ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON public.stock_takes
    USING (organisation_id = public.current_organisation_id())
    WITH CHECK (organisation_id = public.current_organisation_id());
CREATE POLICY tenant_isolation ON public.stock_take_counts
    USING (organisation_id = public.current_organisation_id())
    WITH CHECK (organisation_id = public.current_organisation_id());
CREATE POLICY tenant_isolation ON public.stock_take_scans
    USING (organisation_id = public.current_organisation_id())
    WITH CHECK (organisation_id = public.current_organisation_id());
GRANT SELECT, INSERT, UPDATE ON public.stock_takes, public.stock_take_counts TO inventory_app;
GRANT SELECT, INSERT ON public.stock_take_scans TO inventory_app;
