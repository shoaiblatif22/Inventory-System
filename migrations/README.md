# Database migrations

Compose runs `alembic upgrade head` after PostgreSQL initializes its local logins
and before starting the API and worker. The migration runner owns the schema;
its `DATABASE_URL` is separate from the runtime service URLs.

For future schema changes, add an Alembic revision and update [`schema.sql`](../schema.sql)
and the [database diagram](../docs/database.md) in the same change. The SQL
snapshot is documentation; Alembic is the only schema installer in Compose.
