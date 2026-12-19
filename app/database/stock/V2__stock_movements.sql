-- Stock database V2: an append-only history of every stock change.
-- Only the stock module writes here. It inserts a movement and updates stock_levels with one
-- atomic UPDATE in the same transaction, so the cached quantity always matches the movements.
-- Never edit it once released: add V3__description.sql instead.
CREATE TABLE public.stock_movements (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    organisation_id uuid NOT NULL DEFAULT public.current_organisation_id(),
    sku text NOT NULL,
    kind text NOT NULL CHECK (kind IN ('receipt', 'adjustment', 'sale', 'count')),
    quantity_change integer NOT NULL CHECK (quantity_change <> 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (organisation_id, sku) REFERENCES public.stock_levels (organisation_id, sku)
);
CREATE INDEX stock_movements_history ON public.stock_movements (organisation_id, sku, id);

ALTER TABLE public.stock_movements ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON public.stock_movements
    USING (organisation_id = public.current_organisation_id())
    WITH CHECK (organisation_id = public.current_organisation_id());
-- Append-only: the app may record and read movements, never change or remove them.
GRANT SELECT, INSERT ON public.stock_movements TO inventory_app;
