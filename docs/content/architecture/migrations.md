---
title: Migrations and roles
sidebar_position: 3
---

Run the cluster bootstrap once per PostgreSQL server as a role administrator.
`app/database/init.sql` creates the `inventory_app` group role, the `catalogue` and `stock`
databases and the local `inventory_api` login if they are missing; it is safe to repeat.
Compose runs it on a new volume and CI runs it before the tests. On a deployed server, run it
without its last block and provision runtime logins yourself, each a member of `inventory_app`
only. PostgreSQL does not rerun init scripts on an
existing volume, so after pulling a change to them run `docker compose down -v` first.

One Alembic history migrates both databases, and each keeps its own `alembic_version` table.
Run `alembic upgrade head` from the repository root with both URLs set to the owner login:

```sh
psql "$PGADMIN_DSN" -v ON_ERROR_STOP=1 -f app/database/init.sql
export CATALOGUE_DATABASE_URL=postgresql+psycopg://postgres:…@host/catalogue
export STOCK_DATABASE_URL=postgresql+psycopg://postgres:…@host/stock
alembic upgrade head
```

The owner must be able to install `pg_trgm` in the catalogue database. Runtime logins must not
own the tables or have `BYPASSRLS`. Another upgrade at head is a no-op.

A revision's `upgrade(engine_name)` and `downgrade(engine_name)` receive `catalogue` or `stock`,
so one revision can change either database or both. `0001_baseline` runs the SQL in
`app/database/<module>/0001_baseline.sql`. For every schema change add a new revision and
update the [database page](database.md); never edit a released revision or its SQL.
