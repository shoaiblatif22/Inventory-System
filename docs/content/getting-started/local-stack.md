---
title: Run locally
sidebar_position: 1
---

From the repository root, with Docker running and the Docker Compose plugin
installed:

```sh
docker compose up
```

The stack starts the API at <http://localhost:8000> and PostgreSQL 18. These credentials are
for local development only.

On an empty volume, PostgreSQL creates the `catalogue` and `stock` databases, the
`inventory_app` role and the API's login. Compose then runs Flyway to install
each module's tables before starting the API. If your volume predates the split into module
databases, run `docker compose down --volumes` first. For a staging or RDS database, see the
[role bootstrap and upgrade instructions](../architecture/migrations.md). Data is isolated by
shop and kept in a named volume mounted at `/var/lib/postgresql`.

For a background start that waits for the services to be healthy:

```sh
docker compose up --wait --wait-timeout 120
curl --fail http://localhost:8000/health
```

The startup target is two minutes, including image downloads and the local
build. `GET /health` returns
HTTP 200 with `{"status":"ok"}` when the API process is responding. Compose
also checks access to both databases with the API's login; `/health` itself
remains a liveness check. Interactive OpenAPI docs are at `/docs` and the
OpenAPI schema is at `/openapi.json`.

## Demo data for manual testing

Load a demo shop with 18 products, barcodes (including a 12-can case barcode) and opening
stock. The script connects to the catalogue database and then to the stock database:

```sh
docker compose exec -T postgres psql -U postgres -d catalogue -f - < app/database/seed/demo-shop.sql
```

Then open <http://localhost:8000/docs>, choose an endpoint, click **Try it out**
and put `00000000-0000-4000-8000-00000000d3e0` in the `X-Organisation-ID`
field. Some things to try:

- `GET /products` lists the 17 active products; add `archived=true` for the
  discontinued `CHOC-XMAS`.
- `GET /products/by-barcode/{barcode}` with `5000112637922` (one can) or
  `15000112637929` (a case of 12).
- `DELETE /products/{sku}` on `COLA-ZERO` archives it, because it has been
  stocked; on `PHONE-CARD` it deletes it, because it never has.
- Import `app/database/seed/demo-import.csv`. The response has the result: two products
  created, one updated and two rejected rows. `GET /products/imports/{id}` shows it again. The body is raw CSV, which is easiest to send
  from a terminal:

  ```sh
  curl -H "X-Organisation-ID: 00000000-0000-4000-8000-00000000d3e0" \
    -H "Content-Type: text/csv" --data-binary @app/database/seed/demo-import.csv \
    http://localhost:8000/products/imports
  ```

## Back office pages

Open <http://localhost:8000/> for the back office: the product list with search,
add stock and archive, each product's details and barcodes, CSV import with its
results, stock take and the till. Compose sets `DEV_ORGANISATION_ID` to the demo shop, so the pages
show the demo data without any header. That setting only works with
`APP_ENV=development`, until sign-in exists.

Run the script again at any time to reset the demo shop. Other shops are left
alone.

## Rebuild with the latest images

`docker compose up` rebuilds the API image every time, but from Docker's cache and from the
base images you already have. It does not fetch newer `python:3.13-slim`, `postgres:18` or
`flyway/flyway:11` images. To bring everything up to date, for example after a base image
security fix or when the stack behaves differently from CI:

```sh
docker compose down
docker compose pull --ignore-buildable    # newest postgres:18 and flyway/flyway:11
docker compose build --pull --no-cache    # newest python:3.13-slim, API rebuilt from scratch
docker compose up --wait --wait-timeout 120
```

Your data survives this. If a pull request changed the baseline migrations or `init.sql`, run
`docker compose down --volumes` instead of `docker compose down` so PostgreSQL starts from an
empty volume, then load the [demo data](#demo-data-for-manual-testing) again.

For the dev container, run **Dev Containers: Rebuild Container** from the VS Code command
palette after `.devcontainer/` changes, or **Dev Containers: Rebuild Without Cache** to also
fetch the newest `python:3.14-slim-trixie` and reinstall everything into the container's
virtualenv (`/home/vscode/.venv`). A `.venv` folder in the repository is not used by the dev
container; one left over from an older setup can be deleted.

## Troubleshooting

**`postgres` exits with code 1 and the log says `init.sql: error: could not read from input
file: Is a directory`.** Compose was run inside an older dev container. The dev container
uses the host's Docker daemon, so `./app/database/init.sql` and the Flyway folders were looked
up on the host at the container's path, which does not exist there, and Docker mounted empty
directories instead. The dev container now mounts the repository at the same path as on the
host. Run **Dev Containers: Rebuild Container**, then start again from an empty volume:

```sh
docker compose down --volumes --remove-orphans
docker compose up --build -d --wait
```

**`Found orphan containers` (`worker`, `migrate`, `rabbitmq`).** Those services were removed
from `compose.yaml`. Add `--remove-orphans` to `docker compose down` or `up` once to delete
them.

**`catalogue` or `stock` database does not exist.** The volume predates the split into module
databases, so `init.sql` never ran on it. Run `docker compose down --volumes` and start again.

## Stopping

Use `docker compose down` to stop the stack and keep the PostgreSQL volume.
Use `docker compose down --volumes` to delete local data and reinitialize on
next start.
