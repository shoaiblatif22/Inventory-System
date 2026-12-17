# Database migrations

One Alembic history migrates both module databases (catalogue and stock); each database keeps
its own `alembic_version` table. A revision's `upgrade(engine_name)` receives `catalogue` or
`stock`. Run `alembic upgrade head` from the repository root with `CATALOGUE_DATABASE_URL` and
`STOCK_DATABASE_URL` set to an owner login.

See [Migrations and roles](../../../docs/content/architecture/migrations.md) in the documentation site.
