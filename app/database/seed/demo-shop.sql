-- Demo shop for trying the API by hand at http://localhost:8000/docs.
-- Usage: docker compose exec -T postgres psql -U postgres -d catalogue -f - < app/database/seed/demo-shop.sql
-- It fills the catalogue database, then connects to the stock database for opening stock.
-- Running it again resets the demo shop to this data. Other shops are not touched.
-- Use this shop in the docs page's X-Organisation-ID field:
--     00000000-0000-4000-8000-00000000d3e0
\set ON_ERROR_STOP on
\set shop '00000000-0000-4000-8000-00000000d3e0'

BEGIN;

INSERT INTO organisations (id, name) VALUES (:'shop', 'Demo corner shop')
ON CONFLICT (id) DO UPDATE SET name = EXCLUDED.name;

-- Clear the demo shop's data, children first.
DELETE FROM product_identifiers WHERE organisation_id = :'shop';
DELETE FROM products WHERE organisation_id = :'shop';
DELETE FROM product_imports WHERE organisation_id = :'shop';

-- Products: SKU, name, price in pence (VAT included), VAT rate. Stock is set further down.
INSERT INTO products (organisation_id, sku, name, price_pence, vat_rate_code)
SELECT :'shop', sku, name, price, vat FROM (VALUES
    ('COLA-330',    'Cola 330ml can',             90, 'standard'),
    ('COLA-ZERO',   'Cola Zero 330ml can',        90, 'standard'),
    ('WATER-500',   'Still water 500ml',          75, 'standard'),
    ('OJ-1L',       'Orange juice 1L',           185, 'standard'),
    ('MILK-2PT',    'Semi-skimmed milk 2 pints', 145, 'zero'),
    ('BREAD-WHITE', 'White sliced loaf 800g',    135, 'zero'),
    ('EGGS-6',      'Free range eggs x6',        210, 'zero'),
    ('BUTTER-250',  'Salted butter 250g',        225, 'zero'),
    ('CRISPS-SALT', 'Ready salted crisps 32g',    85, 'standard'),
    ('CHOC-BAR',    'Milk chocolate bar 45g',     95, 'standard'),
    ('BISC-DIG',    'Digestive biscuits 400g',   120, 'zero'),
    ('TEA-80',      'Tea bags x80',              275, 'zero'),
    ('NEWS-DAILY',  'Daily newspaper',           180, 'zero'),
    ('BATT-AA4',    'AA batteries x4',           399, 'standard'),
    ('STAMP-1ST',   'First class stamp',         165, 'exempt'),
    ('LIGHTER',     'Disposable lighter',        100, 'standard'),
    ('PHONE-CARD',  'Phone top-up card',         500, 'exempt')
) AS p (sku, name, price, vat);

-- Discontinued product: archived, so hidden from GET /products unless archived=true.
INSERT INTO products (organisation_id, sku, name, price_pence, vat_rate_code, archived_at)
VALUES (:'shop', 'CHOC-XMAS', 'Christmas selection box', 499, 'standard', now());

-- Barcodes. COLA-330 also has a case barcode (one scan = 12 cans) and a shop label.
INSERT INTO product_identifiers (organisation_id, value, product_id, kind, units_per_scan)
SELECT :'shop', b.value, p.id, b.kind, b.units
FROM (VALUES
    ('COLA-330',    '5000112637922',  'gtin',      1),
    ('COLA-330',    '15000112637929', 'supplier', 12),
    ('COLA-330',    'SHOP-0001',      'internal',  1),
    ('COLA-ZERO',   '5000112638721',  'gtin',      1),
    ('WATER-500',   '5010029000016',  'gtin',      1),
    ('OJ-1L',       '5010029000023',  'gtin',      1),
    ('MILK-2PT',    '5010029000030',  'gtin',      1),
    ('BREAD-WHITE', '5010029000047',  'gtin',      1),
    ('EGGS-6',      '5010029000054',  'gtin',      1),
    ('CRISPS-SALT', '5000328000017',  'gtin',      1),
    ('CRISPS-SALT', '15000328000014', 'supplier', 32),
    ('CHOC-BAR',    '7622210000017',  'gtin',      1),
    ('TEA-80',      '5000208000018',  'gtin',      1),
    ('CHOC-XMAS',   '7622210000024',  'gtin',      1)
) AS b (sku, value, kind, units)
JOIN products p ON p.organisation_id = :'shop' AND p.sku = b.sku;

COMMIT;

-- Opening stock is in the stock database. LIGHTER was stocked and has sold out, so it has a
-- stock row at zero; PHONE-CARD has never been stocked. DELETE /products/{sku} archives
-- products with a stock row and deletes the rest.
\connect stock
BEGIN;
DELETE FROM stock_levels WHERE organisation_id = :'shop';
INSERT INTO stock_levels (organisation_id, sku, quantity_on_hand)
SELECT :'shop', sku, qty FROM (VALUES
    ('COLA-330',    48),
    ('COLA-ZERO',   36),
    ('WATER-500',   24),
    ('OJ-1L',       12),
    ('MILK-2PT',    20),
    ('BREAD-WHITE', 15),
    ('EGGS-6',      18),
    ('BUTTER-250',  10),
    ('CRISPS-SALT', 60),
    ('CHOC-BAR',    40),
    ('BISC-DIG',    14),
    ('TEA-80',       8),
    ('NEWS-DAILY',   5),
    ('BATT-AA4',     6),
    ('STAMP-1ST',   50),
    ('LIGHTER',      0)
) AS s (sku, qty);
COMMIT;

\echo 'Demo shop ready. Paste this into X-Organisation-ID at http://localhost:8000/docs:'
\echo :shop
