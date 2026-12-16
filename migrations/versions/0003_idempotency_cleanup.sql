-- The worker may prune expired keys across shops without bypassing RLS for other queries.
CREATE FUNCTION public.prune_expired_idempotency_keys() RETURNS void
LANGUAGE sql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $$
    DELETE FROM public.idempotency_keys WHERE expires_at <= now();
$$;

REVOKE ALL ON FUNCTION public.prune_expired_idempotency_keys() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.prune_expired_idempotency_keys() TO inventory_worker;
