---
title: Run locally
sidebar_position: 1
---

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
[role bootstrap and upgrade instructions](../architecture/migrations.md). PostgreSQL 18
stores its data in a named volume mounted at `/var/lib/postgresql`. Products
are stored in PostgreSQL and isolated by shop. The worker relays outbox messages to
RabbitMQ and runs nightly idempotency-key cleanup.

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

## Demo data for manual testing

Load a demo shop with 18 products, barcodes (including a 12-can case barcode),
quick keys, opening stock and one completed sale:

```sh
docker compose exec -T postgres psql -U postgres -d inventory -f - < app/database/seed/demo-shop.sql
```

Then open <http://localhost:8000/docs>, choose an endpoint, click **Try it out**
and put `00000000-0000-4000-8000-00000000d3e0` in the `X-Organisation-ID`
field. Some things to try:

- `GET /products` lists the 17 active products; add `archived=true` for the
  discontinued `CHOC-XMAS`.
- `GET /products/by-barcode/{barcode}` with `5000112637922` (one can) or
  `15000112637929` (a case of 12).
- `DELETE /products/{sku}` on `COLA-ZERO` archives it, because it has stock
  history; on `LIGHTER` it deletes it, because it has none.
- Import `app/database/seed/demo-import.csv` (the worker must be running), then look up the
  returned `id` with `GET /products/imports/{id}`: two products created, one
  updated and two rejected rows. The body is raw CSV, which is easiest to send
  from a terminal:

  ```sh
  curl -H "X-Organisation-ID: 00000000-0000-4000-8000-00000000d3e0" \
    -H "Content-Type: text/csv" --data-binary @app/database/seed/demo-import.csv \
    http://localhost:8000/products/imports
  ```

## Back office pages

Open <http://localhost:8000/> for the back office: the product list with search,
add stock and archive, each product's details and barcodes, and CSV import with
its results. Compose sets `DEV_ORGANISATION_ID` to the demo shop, so the pages
show the demo data without any header. That setting only works with
`APP_ENV=development`, until sign-in exists.

Run the script again at any time to reset the demo shop. Other shops are left
alone.

## Stopping

Use `docker compose down` to stop the stack and keep the PostgreSQL volume.
Use `docker compose down --volumes` to delete local data and reinitialize on
next start.
