# Inventory System

Inventory management API for small and medium businesses.

## Get started

From the repository root, with Docker running and the Docker Compose plugin
installed:

```sh
docker compose up
```

The stack starts the API at <http://localhost:8000>, the background worker,
PostgreSQL 18, and RabbitMQ. Open the RabbitMQ management UI at
<http://localhost:15672> and sign in with `inventory` / `local-rabbitmq`.
These credentials are for local development only.

On an empty volume, PostgreSQL bootstraps the cluster-wide `inventory_app` and
`inventory_worker` roles and creates separate API and worker logins. Compose then
runs `alembic upgrade head` to install the 15-table tenant schema before starting
those services. For an existing volume or a staging/RDS database, see the
[role bootstrap and upgrade instructions](migrations/README.md). PostgreSQL 18
stores its data in a named volume mounted at `/var/lib/postgresql`. The API still
stores products in memory; neither its endpoints nor its OpenAPI contract changed.
The worker connects to RabbitMQ but does not yet process jobs.

For a background start that waits for the services to be healthy:

```sh
docker compose up --wait --wait-timeout 120
curl --fail http://localhost:8000/health
```

The startup target is two minutes, including image downloads and the local
build. The smoke test below measures the full cold start. `GET /health` returns
HTTP 200 with `{"status":"ok"}` when the API process is responding. Compose
also checks database access with each service's own login; `/health` itself
remains a liveness check. Interactive OpenAPI docs are at `/docs` and the
OpenAPI schema is at `/openapi.json`.

Use `docker compose down` to stop the stack and keep the PostgreSQL volume.
Use `docker compose down --volumes` to delete local data and reinitialize on
next start.

## Run the tests

With Docker running, run the full suite from the repository root. You do not
need Python, PostgreSQL, RabbitMQ, or a running development stack:

```sh
docker compose -f docker/compose-smoke.yaml run --build --rm smoke
```

This is the same smoke-test command used by CI. The runner starts a private,
empty Docker daemon in a privileged Linux container (so your Docker installation
must allow privileged containers). It does not mount the host Docker socket or
use your local stack's ports or volumes. Run it only from a trusted checkout.

The runner's own setup is outside the startup measurement. Inside it, the test
gives `docker compose up --wait` 120 seconds from invocation, including the
Postgres and RabbitMQ image pulls and the application build. It reports the
elapsed time, calls `/health` and the RabbitMQ management API, checks the volume,
migration and separate database logins, and runs the rest of the Python suite.
That includes all 63 schema behaviour checks from the design reference, run by
pytest against disposable PostgreSQL 18 databases upgraded to the current
Alembic head. To run only those tests against a separate PostgreSQL 18 test
server, bootstrap its roles first, then set `SCHEMA_TEST_DATABASE_URL` to a
`postgresql+psycopg://…` admin URL and run `pytest tests/integration/test_schema.py`.
The tests need permission to create and drop scratch databases and assume the
admin can act as both runtime group roles.

## Repository layout

- `app/platform/`: shared infrastructure, including the health endpoint.
- `app/modules/`: `catalogue`, `stock`, `till`, `stocktake`, `manual_entry`, and
  `integrations` feature packages.
- `app/main.py`: FastAPI entry point and HTTP composition.
- `worker/`: background worker entry point.
- `migrations/`: Alembic migrations. See the [database diagram](docs/database.md)
  and [schema snapshot](schema.sql).
- `tests/`: unit and integration tests.

Use `app.modules.<feature>.service` to call another feature. Do not re-export
internals from a package initializer. Only stock may write `stock_movements`
and `quantity_on_hand`; use the stock service for changes, including initial
balances. See [ADR 0001](docs/adr/0001-modular-monolith.md) for the rationale and
criteria for revisiting the architecture.

## Checks

If preferred, install the development dependencies locally with Python 3.13
(`python -m pip install -e '.[dev]'`), then run:

```sh
ruff check .
mypy
lint-imports
pytest
```

CI runs Ruff, mypy, and import-linter directly. The unit-test step also checks
the import contracts against temporary copies: a till import of `stock.service`
passes, while a till import of `stock._inventory` fails. To reproduce the latter
on a throwaway branch, add `from app.modules.stock import _inventory` to a new
Python file under `app/modules/till/` and run `lint-imports` or `pytest tests/unit`.
