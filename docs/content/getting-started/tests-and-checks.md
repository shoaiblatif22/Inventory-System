---
title: Tests and checks
sidebar_position: 2
---

## Run the tests

```sh
pip install -e ".[dev]"
pytest app/tests/unit -q
docker compose up -d postgres
export FLYWAY_COMMAND="docker run --rm --network host -v $PWD/app/database:/app/database:ro flyway/flyway:11"
SCHEMA_TEST_DATABASE_URL=postgresql+psycopg://postgres:local-postgres@localhost:5432/postgres \
  pytest app/tests/integration -q
```

Integration tests migrate one template pair of catalogue and stock databases with Flyway at
the start of the run, then copy it for each test. `FLYWAY_COMMAND` names the Flyway command
line (default `flyway`; the example above runs it in Docker). The tests need the roles from
`app/database/init.sql`, which Compose installs on a new volume. Without `SCHEMA_TEST_DATABASE_URL` the database tests are skipped.
CI runs the same tests against a PostgreSQL 18 container.

The scanning screen tests (`app/tests/integration/test_stock_take_screen.py`) drive Chromium
with Playwright. Install it once with `python -m playwright install chromium`; without it
those tests are skipped. Set `PLAYWRIGHT_CHROMIUM_PATH` to use a Chromium you already have.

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
