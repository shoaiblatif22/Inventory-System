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

PostgreSQL initializes separate `inventory_app` and `inventory_worker` logins on
an empty volume. Compose applies the Alembic migrations before starting the API
and worker. PostgreSQL 18 stores its data in a named volume mounted at
`/var/lib/postgresql`. The API still stores products in memory; the worker
connects to RabbitMQ but does not yet process jobs.

For a background start that waits for the services to be healthy:

```sh
docker compose up --wait --wait-timeout 120
curl --fail http://localhost:8000/health
```

Allow extra time for the first image download and build. `GET /health` returns
HTTP 200 with `{"status":"ok"}` when the API process is responding. Compose
also checks database access with each service's own login; `/health` itself
remains a liveness check. Interactive OpenAPI docs are at `/docs` and the
OpenAPI schema is at `/openapi.json`.

Use `docker compose down` to stop the stack and keep the PostgreSQL volume.
Use `docker compose down --volumes` to delete local data and reinitialize on
next start.

## Run the tests

No local Python, PostgreSQL, or RabbitMQ setup is needed. From a fresh checkout
(or after changing Python files), build the image and run the tests in it:

```sh
docker compose build api
docker compose run --rm --no-deps api pytest -q
```

The Docker-only test command runs the Python suite without needing to start the
stack. The separate Compose smoke test runs from the host in CI: it starts a
fresh Compose project, calls `/health` and the RabbitMQ management API, checks
the volume, migration and database logins, and runs the containerized suite.
If you already have the Python development dependencies installed locally, run
`pytest tests/integration/test_compose.py` with Docker running and ports 8000 and
15672 free to repeat that check.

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
