-- Demo shop for trying the API by hand at http://localhost:8000/docs.
-- Usage: docker compose exec -T postgres psql -U postgres -d inventory -f - < app/database/seed/demo-shop.sql
-- Running it again resets the demo shop to this data. Other shops are not touched.
-- Use this shop in the docs page's X-Organisation-ID field:
--     00000000-0000-4000-8000-00000000d3e0
\set ON_ERROR_STOP on
\set shop '00000000-0000-4000-8000-00000000d3e0'

BEGIN;

INSERT INTO organisations (id, name) VALUES (:'shop', 'Demo corner shop')
ON CONFLICT (id) DO UPDATE SET name = EXCLUDED.name;

-- Clear the demo shop's data, children first.
DELETE FROM stock_movements WHERE organisation_id = :'shop';
DELETE FROM stock_take_counts WHERE organisation_id = :'shop';
DELETE FROM stock_takes WHERE organisation_id = :'shop';
DELETE FROM sale_lines WHERE organisation_id = :'shop';
DELETE FROM sales WHERE organisation_id = :'shop';
DELETE FROM quick_keys WHERE organisation_id = :'shop';
DELETE FROM product_identifiers WHERE organisation_id = :'shop';
DELETE FROM products WHERE organisation_id = :'shop';
DELETE FROM product_imports WHERE organisation_id = :'shop';
DELETE FROM idempotency_keys WHERE organisation_id = :'shop';
DELETE FROM inbox WHERE organisation_id = :'shop';
DELETE FROM outbox WHERE organisation_id = :'shop';

-- Products: SKU, name, price in pence (VAT included), VAT rate, stock, barcode.
INSERT INTO products (organisation_id, sku, name, price_pence, vat_rate_code, quantity_on_hand)
SELECT :'shop', sku, name, price, vat, qty FROM (VALUES
    ('COLA-330',    'Cola 330ml can',            90, 'standard', 48),
    ('COLA-ZERO',   'Cola Zero 330ml can',       90, 'standard', 36),
    ('WATER-500',   'Still water 500ml',         75, 'standard', 24),
    ('OJ-1L',       'Orange juice 1L',          185, 'standard', 12),
    ('MILK-2PT',    'Semi-skimmed milk 2 pints', 145, 'zero',     20),
    ('BREAD-WHITE', 'White sliced loaf 800g',   135, 'zero',     15),
    ('EGGS-6',      'Free range eggs x6',       210, 'zero',     18),
    ('BUTTER-250',  'Salted butter 250g',       225, 'zero',     10),
    ('CRISPS-SALT', 'Ready salted crisps 32g',   85, 'standard', 60),
    ('CHOC-BAR',    'Milk chocolate bar 45g',    95, 'standard', 40),
    ('BISC-DIG',    'Digestive biscuits 400g',  120, 'zero',     14),
    ('TEA-80',      'Tea bags x80',             275, 'zero',      8),
    ('NEWS-DAILY',  'Daily newspaper',          180, 'zero',      5),
    ('BATT-AA4',    'AA batteries x4',          399, 'standard',  6),
    ('STAMP-1ST',   'First class stamp',        165, 'exempt',   50),
    ('LIGHTER',     'Disposable lighter',       100, 'standard',  0),
    ('PHONE-CARD',  'Phone top-up card',        500, 'exempt',    0)
) AS p (sku, name, price, vat, qty);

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

-- Till quick keys for items without a barcode.
INSERT INTO quick_keys (organisation_id, position, product_id)
SELECT :'shop', k.position, p.id
FROM (VALUES (0, 'NEWS-DAILY'), (1, 'STAMP-1ST'), (2, 'PHONE-CARD'))
    AS k (position, sku)
JOIN products p ON p.organisation_id = :'shop' AND p.sku = k.sku;

-- Opening stock as receipts, so every stocked product has history
-- (DELETE /products/{sku} archives those; LIGHTER and PHONE-CARD have none and are deleted).
INSERT INTO stock_movements (organisation_id, product_id, change_qty, movement_type, note)
SELECT organisation_id, id, quantity_on_hand, 'receipt', 'Demo opening stock'
FROM products WHERE organisation_id = :'shop' AND quantity_on_hand > 0;

-- One completed sale: two colas and a newspaper.
WITH sale AS (
    INSERT INTO sales (organisation_id, status, closed_at)
    VALUES (:'shop', 'completed', now()) RETURNING id
), lines AS (
    INSERT INTO sale_lines (organisation_id, sale_id, product_id, source, quantity,
                            unit_price_pence, vat_rate_code, vat_rate_bp, entry_id)
    SELECT :'shop', sale.id, p.id, 'scan', l.qty, p.price_pence, p.vat_rate_code,
           CASE p.vat_rate_code WHEN 'standard' THEN 2000 WHEN 'reduced' THEN 500 ELSE 0 END,
           gen_random_uuid()
    FROM sale, (VALUES ('COLA-330', 2), ('NEWS-DAILY', 1)) AS l (sku, qty)
    JOIN products p ON p.organisation_id = :'shop' AND p.sku = l.sku
    RETURNING id, product_id, quantity
)
INSERT INTO stock_movements (organisation_id, product_id, change_qty, movement_type, sale_line_id)
SELECT :'shop', product_id, -quantity, 'sale', id FROM lines;

UPDATE products p SET quantity_on_hand = quantity_on_hand - 2
WHERE organisation_id = :'shop' AND sku = 'COLA-330';
UPDATE products p SET quantity_on_hand = quantity_on_hand - 1
WHERE organisation_id = :'shop' AND sku = 'NEWS-DAILY';

COMMIT;

\echo 'Demo shop ready. Paste this into X-Organisation-ID at http://localhost:8000/docs:'
\echo :shop
