# Database migrations

This directory is reserved for Alembic migrations. The application currently uses
in-memory inventory storage, so there is no database schema to migrate. When
introducing a schema change, add the Alembic migration and update `schema.sql`
and the database diagram in the same change.
