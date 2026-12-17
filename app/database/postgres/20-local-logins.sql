-- Local Compose only. Neither login owns the database or has administrative privileges.
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'inventory_api') THEN
        CREATE ROLE inventory_api LOGIN PASSWORD 'local-app' IN ROLE inventory_app;
    END IF;
EXCEPTION WHEN duplicate_object THEN
    NULL;
END $$;

DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'inventory_worker_login') THEN
        CREATE ROLE inventory_worker_login LOGIN PASSWORD 'local-worker' IN ROLE inventory_worker;
    END IF;
EXCEPTION WHEN duplicate_object THEN
    NULL;
END $$;
