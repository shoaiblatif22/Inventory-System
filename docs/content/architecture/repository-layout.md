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
- `config.py`: settings (`CATALOGUE_DATABASE_URL`, `STOCK_DATABASE_URL`, `APP_ENV`,
  `API_HOST`, `API_PORT`, `LOG_LEVEL`, `OTEL_EXPORTER_OTLP_ENDPOINT`, `OTEL_SERVICE_NAME`), read
  with `pydantic-settings`. No other app module reads the environment (the OpenTelemetry SDK
  still honours its own optional `OTEL_*` variables).
- `telemetry.py`: logging, and OpenTelemetry traces, metrics and logs. See
  [Observability](../operations/observability.md).
- `health.py`: `/health` (liveness) and `/ready` (checks both databases; 503 if either is down).
- `modules/<feature>/`: one package per feature, added when the feature is built.
  `controller.py` holds HTTP endpoints only, `service.py` holds business rules (no FastAPI
  or SQL types), and `repository.py` holds database access, passed into the service.
  Calls go controller -> service -> repository. `interfaces.py` holds the abstract classes
  (`abc.ABC` with `@abstractmethod`) that each layer depends on: controllers take a service
  interface, services take store interfaces, and the concrete services and repositories
  override every abstract method (marked `@override`). Only `__main__.py` names the concrete
  classes (Dependency Inversion Principle). Each module has its own database. Today:
  `catalogue` (products, barcodes and CSV imports, in the `catalogue` database) and `stock`
  (stock levels in the `stock` database, and the product endpoints, which combine both).
- `database/`: `db.py` (the shop-scoped transaction for each module database, used by every
  endpoint), `catalogue/` and `stock/` (each database's Flyway migrations), `init.sql` (role
  and database bootstrap) and `seed/` (demo shop). See [Databases](database.md).
- `tests/`: `unit/` and `integration/` tests.

Use `app.modules.<feature>.service` to call another feature. Do not re-export
internals from a package initializer. Only stock may write stock levels; use the
stock service for changes, including initial balances. See [ADR 0001](../adr/0001-modular-monolith.md) for the rationale and
criteria for revisiting the architecture.
