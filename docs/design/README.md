# Design reference

Target files that backlog stories build towards. They are not run by the app or CI as they are.

- `schema-v2.sql`: the target database schema (`schema.sql` v2), with 15 tables, row-level
  security policies, indexes and the `inventory_app` / `inventory_worker` roles. Issue #8
  turns it into Alembic migrations. Cluster roles belong in the bootstrap step
  (`docker/postgres/`), not in a migration.
- `test_schema.py`: 63 behaviour checks for that schema against a real Postgres. It's a
  standalone script (`python3 test_schema.py` against a database with the schema loaded).
  Issue #8 ports it to pytest under `tests/`.
