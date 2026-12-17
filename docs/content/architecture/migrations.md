---
title: Migrations and roles
sidebar_position: 3
---

Run the cluster bootstrap once per PostgreSQL server as a role administrator.
`app/database/postgres/10-roles.sql` creates the `inventory_app` group role and the `catalogue`
and `stock` databases if they are missing; it is safe to repeat. Provision runtime logins
separately and make each a member of `inventory_app` only. Compose does both on a new volume,
with `10-roles.sql` and `20-local-logins.sql`. PostgreSQL does not rerun init scripts on an
existing volume, so after pulling a change to them run `docker compose down -v` first.

One Alembic history migrates both databases, and each keeps its own `alembic_version` table.
Run `alembic upgrade head` from the repository root with both URLs set to the owner login:

```sh
psql "$PGADMIN_DSN" -v ON_ERROR_STOP=1 -f app/database/postgres/10-roles.sql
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
