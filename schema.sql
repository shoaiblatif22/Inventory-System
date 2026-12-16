-- Snapshot of the application schema at Alembic revision 0001_inventory.
-- Compose applies the Alembic migration, not this file.
CREATE SCHEMA inventory;

CREATE TABLE inventory.products (
    sku text PRIMARY KEY CONSTRAINT products_sku_nonempty CHECK (sku <> ''),
    name text NOT NULL CONSTRAINT products_name_nonempty CHECK (name <> ''),
    quantity_on_hand bigint NOT NULL DEFAULT 0
        CONSTRAINT products_quantity_nonnegative CHECK (quantity_on_hand >= 0)
);

GRANT USAGE ON SCHEMA inventory TO inventory_app, inventory_worker;
GRANT SELECT, INSERT, UPDATE, DELETE ON inventory.products TO inventory_app;
GRANT SELECT ON inventory.products TO inventory_worker;
