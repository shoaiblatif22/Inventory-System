-- Cluster bootstrap (local and deployed PostgreSQL). Run as a role administrator.
-- Do not change attributes or memberships of existing roles.
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'inventory_app') THEN
        CREATE ROLE inventory_app NOLOGIN;
    END IF;
EXCEPTION WHEN duplicate_object THEN
    NULL;
END $$;

DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'inventory_worker') THEN
        CREATE ROLE inventory_worker NOLOGIN;
    END IF;
EXCEPTION WHEN duplicate_object THEN
    NULL;
END $$;
