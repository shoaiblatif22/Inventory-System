---
title: Databases
sidebar_position: 2
---

Each module has its own PostgreSQL database on the same server. A module reads and writes only
its own database, and other modules reach its data through its service.

```mermaid
erDiagram
    ORGANISATIONS ||--o{ PRODUCTS : owns
    ORGANISATIONS ||--o{ PRODUCT_IMPORTS : uploads
    PRODUCTS ||--o{ PRODUCT_IDENTIFIERS : has
    PRODUCT_IMPORTS {
        uuid id PK
        integer created_count
        jsonb rejected "line and reason per rejected row"
    }
    STOCK_LEVELS {
        uuid organisation_id PK
        text sku PK "matches products.sku in the catalogue database"
        integer quantity_on_hand "never below zero"
    }
```

| Database | Module | Tables |
| --- | --- | --- |
| `catalogue` | `app/modules/catalogue` | `organisations`, `products`, `product_identifiers` (barcodes), `product_imports` |
| `stock` | `app/modules/stock` | `stock_levels` |

The API reads `CATALOGUE_DATABASE_URL` and `STOCK_DATABASE_URL`. There are no foreign keys or
transactions across databases: stock rows are keyed by shop and SKU, and a product with no
stock row holds zero units. The stock service writes the catalogue first and the stock database
second, so a failure between the two leaves at worst a product with zero stock.

Every table enforces row-level security. Each request opens one transaction per database and
sets the shop with `SELECT set_config('app.organisation_id', '<uuid>', true)`; without a shop
no rows are visible. The API connects as a login that inherits `inventory_app`, not as the
table owner, and refuses to start a request on any more powerful login.

`pg_trgm` supports SKU and name search in the catalogue.

DDL: [`app/database/catalogue/`](https://github.com/shoaiblatif22/Inventory-System/tree/main/app/database/catalogue)
and [`app/database/stock/`](https://github.com/shoaiblatif22/Inventory-System/tree/main/app/database/stock).
See [migrations and roles](migrations.md).
