---
title: Repository layout
sidebar_position: 1
---

- `app/__main__.py`: entry point (`python -m app`). Loads config and wires
  repository -> service -> controller.
- `app/config.py`: settings (`DATABASE_URL`, `APP_ENV`, `API_HOST`, `API_PORT`), read with
  `pydantic-settings`. No other module reads the environment.
- `app/platform/`: shared infrastructure; `controller.py` holds `/health` and `/ready`,
  `observability.py` correlation IDs and JSON logs (also used by the worker).
- `app/modules/<feature>/`: one package per feature, added when the feature is built.
  `controller.py` holds HTTP endpoints only, `service.py` holds business rules (no FastAPI
  or SQL types), and `repository.py` holds database access, passed into the service.
  Calls go controller -> service -> repository. Today: `catalogue` (product model) and
  `stock` (product and stock endpoints, rules and storage).
- `worker/`: background worker (`python -m worker`), with its settings in `worker/config.py`.
  `worker/relay/` is the outbox relay: `repository.py` (outbox rows), `broker.py` (RabbitMQ
  topology and confirmed publishing) and `service.py` (the relay). `worker/consumers/` is the
  consumer framework: `broker.py` (deliveries and acks), `service.py` (inbox, retries, dead
  letters) and `repository.py` (inbox and retry rows). `probes.py` serves the worker's
  `/health`, `/ready` and `/metrics`; `metrics.py` defines the Prometheus metrics.
- `migrations/`: Alembic migrations. See the [database diagram](database.md)
  and [schema snapshot](https://github.com/shoaiblatif22/Inventory-System/blob/main/schema.sql).
- `tests/`: unit and integration tests.

Use `app.modules.<feature>.service` to call another feature. Do not re-export
internals from a package initializer. Only stock may write `stock_movements`
and `quantity_on_hand`; use the stock service for changes, including initial
balances. See [ADR 0001](../adr/0001-modular-monolith.md) for the rationale and
criteria for revisiting the architecture.
