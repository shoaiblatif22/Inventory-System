-- Stock database V8: completing a sale (ADR 0006). Completion records the payment method and
-- writes one sale movement per line, linked to the sale. A sale can take stock below zero (the
-- customer is holding the item, so the record was wrong); those products go on the recount
-- list. Adjustments still can't make stock negative: the stock module checks that itself.
-- Never edit it once released: add V9__description.sql instead.
ALTER TABLE public.sales ADD COLUMN payment_method text
    CHECK (payment_method IN ('cash', 'card', 'other'));
ALTER TABLE public.sales ADD CONSTRAINT completed_sales_have_a_payment_method
    CHECK ((status = 'completed') = (payment_method IS NOT NULL));

ALTER TABLE public.stock_movements ADD COLUMN sale_id uuid;
ALTER TABLE public.stock_movements ADD CONSTRAINT stock_movements_sale
    FOREIGN KEY (organisation_id, sale_id) REFERENCES public.sales (organisation_id, id);
ALTER TABLE public.stock_movements ADD CONSTRAINT sale_links_are_sale_movements
    CHECK (sale_id IS NULL OR kind = 'sale');

ALTER TABLE public.stock_levels DROP CONSTRAINT stock_levels_quantity_on_hand_check;
