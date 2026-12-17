-- Local and CI bootstrap, run once per PostgreSQL server as an administrator (Compose runs it
-- on a new volume). Safe to repeat. Creates the role the API's logins belong to, a database per
-- module, and the local API login. The password is for local development only: on a deployed
-- server, run everything except the last block and provision the login yourself.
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

-- Local API login. It neither owns the tables nor has administrative privileges, so
-- row-level security applies to it.
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'inventory_api') THEN
        CREATE ROLE inventory_api LOGIN PASSWORD 'local-app' IN ROLE inventory_app;
    END IF;
EXCEPTION WHEN duplicate_object THEN
    NULL;
END $$;
