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

[Flyway](https://flywaydb.org) migrates each database from its own folder of plain SQL files:
`app/database/catalogue/` and `app/database/stock/`. Files are named `V<number>__<description>.sql`
(`V1__baseline.sql`, then `V2__add_something.sql`) and run once, in order. Flyway records them
in a `flyway_schema_history` table in each database, so migrating again does nothing. See
[ADR 0005](../adr/0005-flyway-over-alembic.md) for why it replaced Alembic.

Compose runs one Flyway container per database before the API starts. To run it yourself,
use the `flyway/flyway` image or the [command-line tool](https://documentation.red-gate.com/flyway/flyway-cli-and-api/download-and-installation),
as the table owner:

```sh
psql "$PGADMIN_DSN" -v ON_ERROR_STOP=1 -f app/database/init.sql
flyway -url=jdbc:postgresql://host/catalogue -user=postgres -password=… \
  -locations=filesystem:app/database/catalogue migrate
flyway -url=jdbc:postgresql://host/stock -user=postgres -password=… \
  -locations=filesystem:app/database/stock migrate
```

The owner must be able to install `pg_trgm` in the catalogue database. Runtime logins must not
own the tables or have `BYPASSRLS`.

For every schema change add a new `V<next>__description.sql` file in the module's folder and
update the [database page](database.md). Never edit a migration that has been released:
Flyway refuses to run if a file it already applied has changed.
