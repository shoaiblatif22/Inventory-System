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
build. `GET /health` returns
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

## Product catalogue

Prices are in pence and include VAT. `POST /products` needs `sku`, `name` and
`price_pence`; `vat_rate` (`standard`, `reduced`, `zero`, `exempt`) defaults to
`standard`. A SKU already used in the shop returns `409`; other shops are
unaffected. `PATCH /products/{sku}` edits `name`, `price_pence`, `vat_rate` or
`archived`; sale lines keep the price and VAT rate they were sold at.
`GET /products` accepts `sku`, `archived`, `limit` (1–200, default 50) and
`offset`.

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

```sh
pip install -e ".[dev]"
pytest tests/unit -q
docker compose up -d postgres
for f in docker/postgres/*.sql; do docker compose exec -T postgres psql -U postgres -d inventory -f - < "$f"; done
SCHEMA_TEST_DATABASE_URL=postgresql+psycopg://postgres:local-postgres@localhost:5432/inventory \
  pytest tests/integration -q
```

The integration tests include the 63 schema behaviour checks, run against disposable
PostgreSQL 18 databases at Alembic head. Without `SCHEMA_TEST_DATABASE_URL` the database
tests are skipped. CI runs the same tests against a PostgreSQL 18 container.

## CI/CD

`.github/workflows/ci-cd.yml` calls the shared Toolkit template (build, test, Docker build,
Docker push). Every push and PR is built and tested and its image is built. On `main` the
image push to `ghcr.io/shoaiblatif22/inventory-system` waits for a manual approval in the
`registry` environment (the run shows **Review deployments**).

## Repository layout

- `app/__main__.py`: entry point (`python -m app`). Loads config and wires
  repository -> service -> controller.
- `app/config.py`: settings (`DATABASE_URL`, `APP_ENV`, `API_HOST`, `API_PORT`), read with
  `pydantic-settings`. No other module reads the environment.
- `app/platform/`: shared infrastructure; `controller.py` holds the health endpoint.
- `app/modules/<feature>/`: one package per feature, added when the feature is built.
  `controller.py` holds HTTP endpoints only, `service.py` holds business rules (no FastAPI
  or SQL types), and `repository.py` holds database access, passed into the service.
  Calls go controller -> service -> repository. Today: `catalogue` (product model) and
  `stock` (product and stock endpoints, rules and storage).
- `worker/`: background worker (`python -m worker`), with its settings in `worker/config.py`.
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

CI runs Ruff, mypy, and import-linter directly. Import-linter also enforces the
controller -> service -> repository direction. The unit-test step checks the import
contracts against temporary copies: a catalogue import of `stock.service` passes, while a
catalogue import of `stock.repository` fails.
