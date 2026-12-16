# Local database schema

```mermaid
erDiagram
    PRODUCTS {
        text sku PK
        text name
        bigint quantity_on_hand
    }
```

`inventory.products` is owned by the migration runner. `inventory_app` can
read and write products; `inventory_worker` has read-only access. Neither
runtime login can create objects in the `inventory` schema. The API still uses
in-memory storage; the table is initialized for future persistence work.
