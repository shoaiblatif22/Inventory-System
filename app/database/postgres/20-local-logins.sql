-- Local Compose only. The login neither owns the databases nor has administrative privileges.
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'inventory_api') THEN
        CREATE ROLE inventory_api LOGIN PASSWORD 'local-app' IN ROLE inventory_app;
    END IF;
EXCEPTION WHEN duplicate_object THEN
    NULL;
END $$;
