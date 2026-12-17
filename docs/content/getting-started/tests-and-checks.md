---
title: Tests and checks
sidebar_position: 2
---

## Run the tests

```sh
pip install -e ".[dev]"
pytest app/tests/unit -q
docker compose up -d postgres
SCHEMA_TEST_DATABASE_URL=postgresql+psycopg://postgres:local-postgres@localhost:5432/postgres \
  pytest app/tests/integration -q
```

Integration tests create a fresh pair of catalogue and stock databases per test and migrate
them to Alembic head. They need the roles from `app/database/postgres/`, which Compose
installs on a new volume. Without `SCHEMA_TEST_DATABASE_URL` the database tests are skipped.
CI runs the same tests against a PostgreSQL 18 container.

## Checks

If preferred, install the development dependencies locally with Python 3.13
(`python -m pip install -e '.[dev]'`), then run:

```sh
ruff check .
mypy
lint-imports
pytest
```

CI runs Ruff, mypy, and import-linter directly. Import-linter also enforces the
controller -> service -> repository direction. The unit-test step checks the import
contracts against temporary copies: a catalogue import of `stock.service` passes, while a
catalogue import of `stock.repository` fails.

## Scanner lookup load test

`load/` holds a [k6](https://grafana.com/docs/k6/latest/) test for
`GET /products/by-barcode/{barcode}`. The target is p95 under 100 ms with
20,000 products. Seed a shop against a running stack, then point k6 at the API:

```sh
shop_id=$(docker compose exec -T postgres psql -U postgres -d catalogue -Atq \
  -v products=20000 -f - < load/seed-catalogue.sql)
k6 run --no-usage-report -e SHOP_ID=$shop_id -e PRODUCTS=20000 load/scanner-lookup.js
```

`VUS` (default 10) and `DURATION` (default `30s`) change the load. k6 exits
non-zero if p95 reaches 100 ms or any lookup fails. Run it against staging once
one exists; on a laptop with one API process, p95 was 84 ms at 10 users and
9 ms at 1 user.
