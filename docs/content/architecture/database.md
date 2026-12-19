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
    STOCK_LEVELS ||--o{ STOCK_MOVEMENTS : "changed by"
    STOCK_LEVELS {
        uuid organisation_id PK
        text sku PK "matches products.sku in the catalogue database"
        integer quantity_on_hand "below zero only after a sale"
    }
    SALES ||--o{ SALE_LINES : contains
    SALE_LINES {
        uuid id PK
        uuid scan_id "unique per sale, so a retry adds one line"
        text sku
        integer units
        integer unit_price_pence "as charged"
        text vat_rate "as charged"
        timestamptz removed_at "set when the cashier removes it; kept for the record"
    }
    SALES {
        uuid id PK
        text status "open, completed or cancelled"
        text payment_method "cash, card or other; set when completed"
        timestamptz opened_at
        timestamptz closed_at
    }
    STOCK_TAKES ||--o{ STOCK_TAKE_COUNTS : counts
    STOCK_TAKE_COUNTS ||--o{ STOCK_TAKE_SCANS : "added by"
    STOCK_TAKES {
        uuid id PK
        text status "open, completed or cancelled; one open per shop"
        timestamptz started_at
        timestamptz ended_at
    }
    STOCK_TAKE_COUNTS {
        uuid stock_take_id PK
        text sku PK
        integer counted
    }
    STOCK_TAKE_SCANS {
        uuid stock_take_id PK
        uuid scan_id PK "client-generated, so a retry counts once"
        integer units
        integer counted "running total returned to the screen"
    }
    STOCK_MOVEMENTS {
        bigint id PK
        text sku FK
        text kind "receipt, adjustment, sale or count"
        integer quantity_change "never zero"
        text note "optional, such as a write-off reason"
        uuid stock_take_id FK "set on count movements only"
        uuid sale_id FK "set on sale movements only"
        timestamptz created_at
    }
```

| Database | Module | Tables |
| --- | --- | --- |
| `catalogue` | `app/modules/catalogue` | `organisations`, `products`, `product_identifiers` (barcodes), `product_imports` |
| `stock` | `app/modules/stock` | `stock_levels`, `stock_movements` (append-only history), `stock_takes`, `stock_take_counts`, `stock_take_scans`, `sales`, `sale_lines` |

The API reads `CATALOGUE_DATABASE_URL` and `STOCK_DATABASE_URL`. There are no foreign keys or
transactions across databases: stock rows are keyed by shop and SKU, and a product with no
stock row holds zero units. The stock service writes the catalogue first and the stock database
second, so a failure between the two leaves at worst a product with zero stock.

The stock module is the only writer of stock. Any feature that changes stock, such as a sale,
calls `ProductServiceInterface.adjust_stock(sku, delta, kind)`. In one transaction the stock
module applies the change with a single atomic `UPDATE ... SET quantity_on_hand =
quantity_on_hand + :delta` (never read, then written back from Python) and records one
`stock_movements` row, so concurrent sales can't lose an update and the cached quantity always
matches the movements. The app role may only insert and read movements, never change or delete
them. Deliveries and adjustments can't take stock below zero, but a completed sale can: the
shop has already sold the item, so the record is wrong, not the sale. `GET /stock/recount`
lists those products for counting. import-linter stops other modules importing the stock repository, and a unit test fails
if code outside the stock module names `stock_levels` or `stock_movements`.

Every table enforces row-level security. Each request opens one transaction per database and
sets the shop with `SELECT set_config('app.organisation_id', '<uuid>', true)`; without a shop
no rows are visible. The API connects as a login that inherits `inventory_app`, not as the
table owner, and refuses to start a request on any more powerful login.

`pg_trgm` supports SKU and name search in the catalogue.

DDL: [`app/database/catalogue/`](https://github.com/shoaiblatif22/Inventory-System/tree/main/app/database/catalogue)
and [`app/database/stock/`](https://github.com/shoaiblatif22/Inventory-System/tree/main/app/database/stock).
See [migrations and roles](migrations.md).
