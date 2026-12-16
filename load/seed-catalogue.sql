-- Seed a shop with a large catalogue for the scanner lookup load test.
-- Usage: psql "$ADMIN_URL" -v products=20000 -f load/seed-catalogue.sql
-- Prints the new shop's id. Barcodes are LOAD0000001, LOAD0000002, ...
\set ON_ERROR_STOP on
BEGIN;
INSERT INTO organisations (name) VALUES ('Load test shop') RETURNING id AS shop_id \gset
INSERT INTO products (organisation_id, sku, name, price_pence)
SELECT :'shop_id', 'LOAD-' || n, 'Load test product ' || n, 100 + n % 500
FROM generate_series(1, :products) AS n;
INSERT INTO product_identifiers (organisation_id, value, product_id, kind)
SELECT p.organisation_id, 'LOAD' || lpad(substr(p.sku, 6), 7, '0'), p.id, 'internal'
FROM products p WHERE p.organisation_id = :'shop_id';
COMMIT;
ANALYZE products;
ANALYZE product_identifiers;
\echo :shop_id
