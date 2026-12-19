-- Stock database V3: an optional note on each movement, such as why stock was written off.
-- Never edit it once released: add V4__description.sql instead.
ALTER TABLE public.stock_movements
    ADD COLUMN note text CHECK (note <> '' AND length(note) <= 500);
