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

Use `docker compose down` to stop the stack and keep the PostgreSQL volume.
Use `docker compose down --volumes` to delete local data and reinitialize on
next start.
