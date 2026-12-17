-- Cluster bootstrap (local and deployed PostgreSQL). Run as a role administrator.
-- Creates one database per module and the NOLOGIN role the API's logins belong to.
-- Do not change attributes or memberships of existing roles.
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'inventory_app') THEN
        CREATE ROLE inventory_app NOLOGIN;
    END IF;
EXCEPTION WHEN duplicate_object THEN
    NULL;
END $$;

SELECT 'CREATE DATABASE catalogue'
WHERE NOT EXISTS (SELECT FROM pg_catalog.pg_database WHERE datname = 'catalogue')\gexec
SELECT 'CREATE DATABASE stock'
WHERE NOT EXISTS (SELECT FROM pg_catalog.pg_database WHERE datname = 'stock')\gexec
