---
title: Repository layout
sidebar_position: 1
---

Three top-level folders, with shared config (`pyproject.toml`, `Dockerfile`,
`compose.yaml`, CI) at the root:

- `app/`: the back end, with its tests and database code.
- `ui/`: the back office pages (Jinja + HTMX). See [ADR 0003](../adr/0003-server-rendered-back-office.md).
- `docs/`: this Docusaurus site. Pages are in `docs/content/`.

Inside `app/`:

- `__main__.py`: API entry point (`python -m app`). Loads config and wires
  repository -> service -> controller, and mounts the `ui` pages.
- `config.py`: settings (`DATABASE_URL`, `APP_ENV`, `API_HOST`, `API_PORT`), read with
  `pydantic-settings`. No other module reads the environment.
- `platform/`: shared infrastructure; `controller.py` holds `/health` and `/ready`,
  `database.py` the connection helpers, `observability.py` correlation IDs and JSON logs
  (also used by the worker).
- `modules/<feature>/`: one package per feature, added when the feature is built.
  `controller.py` holds HTTP endpoints only, `service.py` holds business rules (no FastAPI
  or SQL types), and `repository.py` holds database access, passed into the service.
  Calls go controller -> service -> repository. Today: `catalogue` (product model) and
  `stock` (product and stock endpoints, rules and storage).
- `worker/`: background worker (`python -m app.worker`), with its settings in `worker/config.py`.
  `worker/relay/` is the outbox relay: `repository.py` (outbox rows), `broker.py` (RabbitMQ
  topology and confirmed publishing) and `service.py` (the relay). `worker/consumers/` is the
  consumer framework: `broker.py` (deliveries and acks), `service.py` (inbox, retries, dead
  letters) and `repository.py` (inbox and retry rows). `probes.py` serves the worker's
  `/health`, `/ready` and `/metrics`; `metrics.py` defines the Prometheus metrics.
- `database/`: `migrations/` (Alembic, configured under `[tool.alembic]` in
  `pyproject.toml`), `postgres/` (role bootstrap scripts), `seed/` (demo shop) and the
  [schema snapshot](https://github.com/shoaiblatif22/Inventory-System/blob/main/app/database/schema.sql).
  See the [database diagram](database.md).
- `tests/`: `unit/` and `integration/` tests.

Use `app.modules.<feature>.service` to call another feature. Do not re-export
internals from a package initializer. Only stock may write `stock_movements`
and `quantity_on_hand`; use the stock service for changes, including initial
balances. See [ADR 0001](../adr/0001-modular-monolith.md) for the rationale and
criteria for revisiting the architecture.
