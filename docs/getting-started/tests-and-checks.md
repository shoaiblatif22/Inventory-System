---
title: Tests and checks
sidebar_position: 2
---

## Run the tests

```sh
pip install -e ".[dev]"
pytest tests/unit -q
docker compose up -d postgres rabbitmq
for f in docker/postgres/*.sql; do docker compose exec -T postgres psql -U postgres -d inventory -f - < "$f"; done
SCHEMA_TEST_DATABASE_URL=postgresql+psycopg://postgres:local-postgres@localhost:5432/inventory \
RABBITMQ_TEST_URL=amqp://inventory:local-rabbitmq@localhost:5672/%2F \
RABBITMQ_TEST_CONTAINER=$(docker compose ps -q rabbitmq) \
POSTGRES_TEST_CONTAINER=$(docker compose ps -q postgres) \
  pytest tests/integration -q
```

The outbox relay tests publish to real RabbitMQ. One of them stops and restarts the
`RABBITMQ_TEST_CONTAINER` container to simulate an outage, and a readiness test does the
same with `POSTGRES_TEST_CONTAINER`; without those variables they are skipped.

The integration tests include the 63 schema behaviour checks, run against disposable
PostgreSQL 18 databases at Alembic head. Without `SCHEMA_TEST_DATABASE_URL` the database
tests are skipped. CI runs the same tests against PostgreSQL 18 and RabbitMQ 4 containers.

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
