-- PostgreSQL 18 schema snapshot at Alembic revision 0005_product_imports.
-- These psql includes point to the versioned DDL so the snapshot cannot drift.
-- Cluster roles are provisioned separately by app/database/postgres/10-roles.sql.
-- Use Alembic (not this snapshot) to install the schema and track its revision.
\ir migrations/versions/0002_schema_v2.sql
\ir migrations/versions/0003_idempotency_cleanup.sql
\ir migrations/versions/0004_outbox_attempt.sql
\ir migrations/versions/0005_product_imports.sql
