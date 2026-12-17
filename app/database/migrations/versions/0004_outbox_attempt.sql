-- Retries are delayed outbox rows; the attempt number travels with them as the x-attempt header.
ALTER TABLE public.outbox
    ADD COLUMN attempt integer NOT NULL DEFAULT 1 CHECK (attempt >= 1);
