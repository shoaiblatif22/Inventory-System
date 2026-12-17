# ADR 0004: FastAPI only, with a database per module

**Status:** Accepted

## Context

The app ran a FastAPI service and a background worker. The worker relayed a
transactional outbox to RabbitMQ, consumed jobs with an inbox for duplicate
deliveries, retried and dead-lettered failures, and pruned HTTP idempotency keys.
The only job it ran was the CSV product import. That machinery was most of the
app's moving parts, while the product is still an MVP.

## Decision

- Run one FastAPI app. Remove RabbitMQ, the worker, the outbox, the inbox and
  `Idempotency-Key` support.
- CSV imports run in the request and return their result.
- Each module gets its own PostgreSQL database: `catalogue` (shops, products,
  barcodes, imports) and `stock` (stock levels). Keep the UI and the module
  boundaries from [ADR 0001](0001-modular-monolith.md).
- Start again from one baseline migration, and drop the tables no feature used
  yet (sales, quick keys, stock takes, stock movements and accounting). Add them
  back with the features that need them.

## Consequences

- One process to run and test, with Postgres as the only service.
- No transaction spans both databases. The stock service writes the catalogue
  first and stock second; a product with no stock row holds zero units, so a
  failure between the two writes leaves a product at zero stock, not a broken one.
- A very large CSV import holds the request open while it runs (files are capped
  at 5 MB).
- A client that retries a POST after a dropped connection can repeat it. Add
  idempotency back when the till needs safe retries.
- Local Compose volumes from before this change need `docker compose down --volumes`.
