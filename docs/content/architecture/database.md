---
title: Database schema
sidebar_position: 2
---

```mermaid
erDiagram
    ORGANISATIONS ||--o{ PRODUCTS : owns
    ORGANISATIONS ||--o{ SALES : owns
    ORGANISATIONS ||--o{ STOCK_TAKES : owns
    ORGANISATIONS ||--o{ IDEMPOTENCY_KEYS : scopes
    ORGANISATIONS ||--o{ OUTBOX : produces
    ORGANISATIONS ||--o{ INBOX : processes
    ORGANISATIONS ||--o{ ACCOUNTING_CONNECTIONS : configures
    ORGANISATIONS ||--o{ PRODUCT_IMPORTS : uploads
    PRODUCTS ||--o{ PRODUCT_IDENTIFIERS : has
    PRODUCTS ||--o| QUICK_KEYS : has
    SALES ||--o{ SALE_LINES : contains
    PRODUCTS |o--o{ SALE_LINES : identifies
    STOCK_TAKES ||--o{ STOCK_TAKE_COUNTS : contains
    PRODUCTS ||--o{ STOCK_TAKE_COUNTS : counted_as
    PRODUCTS ||--o{ STOCK_MOVEMENTS : tracks
    SALE_LINES |o--o{ STOCK_MOVEMENTS : generates
    STOCK_TAKES |o--o{ STOCK_MOVEMENTS : reconciles
    ACCOUNTING_CONNECTIONS ||--o{ ACCOUNTING_MAPPINGS : defines
    ACCOUNTING_CONNECTIONS ||--o{ ACCOUNTING_SYNC_JOBS : receives
    IDEMPOTENCY_KEYS {
        uuid organisation_id PK, FK
        text key PK
        timestamptz expires_at "used by nightly cleanup"
    }
    OUTBOX {
        uuid message_id UK
        timestamptz available_at "delayed until"
        timestamptz published_at "set after broker confirm"
        integer attempt "consumer retry number"
    }
    PRODUCT_IMPORTS {
        uuid id PK
        text status "pending, done or failed"
        text source "the uploaded CSV"
        jsonb rejected "line and reason per rejected row"
    }
    INBOX {
        text consumer PK
        uuid message_id PK "one row per consumer and message"
    }
```

The 16 application tables live in `public`. Foreign keys between tenant-owned
rows include `organisation_id`, and all application tables enforce row-level
security for the runtime roles. Set the tenant at the start of a transaction
using `SELECT set_config('app.organisation_id', '<uuid>', true)`. Without a tenant,
no tenant rows are visible. The worker's outbox relay can read and update outbox
messages across tenants; the relay query selects those due for delivery. A consumer
retry is a new outbox row with `attempt` one higher, delayed by `available_at`. The worker
can also call `prune_expired_idempotency_keys()` across shops, but only to delete
expired keys. It does not get cross-shop read access to the key table.

The product API uses the existing policies through a FastAPI transaction
dependency. The API connects as a dedicated login that inherits `inventory_app`,
not as the schema owner or RDS master. The dependency sets the verified or
local-development shop before handler queries. PostgreSQL clears the local
setting at transaction end, and explicitly unscoped requests use an empty
setting so policies deny tenant reads and writes. Keyed POSTs reserve the key,
perform the work, and store the response in that same transaction.

`pg_trgm` supports SKU and name search. The schema allows negative stock so a
sale need not be blocked by a stale stock count.

See the [versioned DDL](https://github.com/shoaiblatif22/Inventory-System/blob/main/app/database/schema.sql) and [bootstrap and upgrade instructions](migrations.md).
