-- Stock database V5: completing a stock take. Each count movement records the stock take that
-- wrote it, so stock history links to it and a repeated completion can return the same result.
-- Never edit it once released: add V6__description.sql instead.
ALTER TABLE public.stock_movements ADD COLUMN stock_take_id uuid;
ALTER TABLE public.stock_movements ADD CONSTRAINT stock_movements_stock_take
    FOREIGN KEY (organisation_id, stock_take_id)
    REFERENCES public.stock_takes (organisation_id, id);
ALTER TABLE public.stock_movements ADD CONSTRAINT count_movements_name_their_stock_take
    CHECK ((kind = 'count') = (stock_take_id IS NOT NULL));
-- Counts and the movements since each product was last counted, for completion.
CREATE INDEX stock_movements_since ON public.stock_movements (organisation_id, sku, created_at);
