-- Stock database V9: a cashier can remove a mis-scanned line from an open sale. The line is
-- kept, marked removed, so the sale's history shows what was scanned; removed lines don't
-- count towards the total or come out of stock. Cancelling a sale only changes its status
-- (V6 already allows it), and stock is untouched because an open sale has taken nothing out.
-- Never edit it once released: add V10__description.sql instead.
ALTER TABLE public.sale_lines ADD COLUMN removed_at timestamptz;

GRANT UPDATE (removed_at) ON public.sale_lines TO inventory_app;
