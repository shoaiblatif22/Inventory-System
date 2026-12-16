-- PostgreSQL 18 schema snapshot at Alembic revision 0002_schema_v2.
-- This psql include points to the frozen v2 DDL so the snapshot cannot drift.
-- Cluster roles are provisioned separately by docker/postgres/10-roles.sql.
-- Use Alembic (not this snapshot) to install the schema and track its revision.
\ir migrations/versions/0002_schema_v2.sql
