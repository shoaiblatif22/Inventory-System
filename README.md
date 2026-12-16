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
stores its data in a named volume mounted at `/var/lib/postgresql`. Products
are stored in PostgreSQL and isolated by shop. The worker maintains its RabbitMQ
connection and runs nightly idempotency-key cleanup.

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

## Shop-scoped product requests

Sign-in is not implemented yet. Local Compose explicitly enables
`APP_ENV=development`, so `/products` and its subroutes accept
`X-Organisation-ID: <shop UUID>`. The UUID must identify an existing
organisation. For example, create a disposable shop in the local database:

```sh
shop_id=$(docker compose exec -T postgres psql -U postgres -d inventory -Atq \
  -c "INSERT INTO public.organisations (name) VALUES ('Demo shop') RETURNING id")
curl --fail -H "X-Organisation-ID: $shop_id" http://localhost:8000/products
```

Do not enable development mode on a shared or deployed API: the header is not
authentication. Outside development it is ignored. Future authentication
middleware can set the verified UUID on `request.state.organisation_id`; the
verified shop always takes precedence. Without a shop, listing returns `[]`,
product lookup and stock adjustment return `404`, and creation returns `403`.
`/health` does not require a shop or a database transaction.

Use a dedicated, non-owner `inventory_app` member login in the API's
`DATABASE_URL`, not the migration owner or the RDS master. Tenant handlers share
one transaction that sets `app.organisation_id` locally before querying data.

## Retrying POST requests

Send an optional `Idempotency-Key` header (1–255 characters) on `POST /products`
or `POST /products/{sku}/stock`. Generate a new key for each intended operation.
If the connection drops, resend the same key, path, and exact request body. The
API replays the original status and JSON body, waiting for the original
transaction if needed. Reusing a key in the same shop with a different path or
body returns `422`. Keys are independent across shops.

The API stores responses for validated, shop-scoped requests, including business
rejections such as an existing SKU. Input validation errors are not stored. If
an unexpected error rolls back the transaction, the retry can perform the work.
The worker deletes keys at least 24 hours old at startup and at midnight UTC.
After deletion a key no longer protects against duplicate work. Without a key,
POST requests behave as before. Scans use `entry_id` instead of this header.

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
That includes all 63 schema behaviour checks from the design reference and the
API shop isolation tests, run against disposable PostgreSQL 18 databases at
Alembic head. To run those tests against a separate PostgreSQL 18 test server,
bootstrap its roles first, then set `SCHEMA_TEST_DATABASE_URL` to a
`postgresql+psycopg://…` admin URL and run `pytest tests/integration/test_schema.py`.
The admin must be able to create and drop scratch databases and test logins,
grant `inventory_app`, and act as both runtime group roles.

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
