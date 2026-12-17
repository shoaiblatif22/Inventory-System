---
title: Migrations and roles
sidebar_position: 3
---

Run the cluster role bootstrap once per PostgreSQL 18 server as a role
administrator. It is safe to repeat against any database on the server: it
creates missing `inventory_app` and `inventory_worker` group roles without
altering existing roles. Provision runtime logins separately and grant each
login membership in its own group only. Compose does both steps on a new volume
using `app/database/postgres/10-roles.sql` and `app/database/postgres/20-local-logins.sql`.
On an existing Compose volume, run those two scripts through `psql` as `postgres`
before restarting the API and worker; PostgreSQL does not rerun init scripts on
an initialized volume. Outside Compose, use only the first script and provision
login credentials through your deployment process.

After bootstrap, run `alembic upgrade head` with `DATABASE_URL` set to the
migration owner's SQLAlchemy PostgreSQL URL (`postgresql+psycopg://…`). For
example, if `PGADMIN_DSN` is a libpq DSN for the cluster administrator:

```sh
psql "$PGADMIN_DSN" -v ON_ERROR_STOP=1 -f app/database/postgres/10-roles.sql
alembic upgrade head
```

The migration owner must be able to install `pg_trgm` in `public` (or it must
already be installed there). Neither runtime login should own the tables or have
`BYPASSRLS`. Once the database is at head, another upgrade is a no-op.

Revision `0002_schema_v2` replaces the empty prototype table `inventory.products`.
If it contains rows, the upgrade stops without deleting them: export the rows
and decide which shop owns them before emptying the prototype and importing
into v2. Downgrading to `0001_inventory` drops the v2 data and recreates the empty
prototype; it does not remove shared roles or `pg_trgm`.

For every schema change, add a new Alembic revision and update the
[`schema.sql` snapshot](https://github.com/shoaiblatif22/Inventory-System/blob/main/app/database/schema.sql) and [database diagram](database.md).
Never edit an already deployed revision or its SQL assets. The snapshot is
for reference; use Alembic to install and track the schema.
