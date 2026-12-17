# ADR 0005: Flyway for database migrations

**Status:** Accepted

## Context

[ADR 0004](0004-database-per-module.md) gave each module its own database, so migrations now
run against two databases. We were using Alembic, but only as a wrapper. Every revision read a
plain SQL file and executed it. We have no ORM, so none of Alembic's model-based tooling
(autogenerate, `op.*` operations) was in use, and a custom `env.py` was needed to run one
history against two databases.

## Decision

Use [Flyway](https://flywaydb.org) instead of Alembic.

- Each module keeps versioned SQL files in `app/database/<module>/` (`V1__baseline.sql`, then
  `V2__...`). Flyway applies each file once, in order, and records it in
  `flyway_schema_history`. It refuses to run if an applied file changes.
- Flyway runs as a container in Compose, as a command-line tool in CI and, later, as a
  pre-sync job in Argo CD. The application image no longer needs Alembic.
- Each database is migrated by its own Flyway run, so there is no multi-database config in code.
- The integration tests migrate one template database per module with Flyway and copy it for
  each test, so a test run migrates twice rather than once per test.

## Consequences

- Migrations are SQL that anyone can read, review and run with `psql`, and they don't depend
  on Python.
- Migrations can run from the Flyway image alone, with no Python install, which suits a
  deploy-time job.
- The community edition of Flyway has no undo migrations. We never used Alembic downgrades
  outside one test, and we'd roll forward with a new migration instead.
- Tests and CI need the Flyway command line. CI downloads it from Redgate on each run (about
  600 MB with its bundled Java runtime, since Maven Central has no runnable CLI), and the
  Compose stack uses the `flyway/flyway` image. This adds a Java runtime to those
  environments, not to the app. If the download proves slow, cache it or run the Docker image.
- Python-based migrations (data backfills that need code) would be awkward. If we need one, a
  separate one-off script is the way, not a Flyway Java migration.
- Existing local volumes need `docker compose down --volumes`, because the history table
  changes from `alembic_version` to `flyway_schema_history`.
