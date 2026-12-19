---
title: Shop-scoped API requests
sidebar_position: 1
---

## Shop scoping

Sign-in is not implemented yet. Local Compose explicitly enables
`APP_ENV=development`, so `/products` and its subroutes accept
`X-Organisation-ID: <shop UUID>`. The UUID must identify an existing
organisation. For example, create a disposable shop in the local database:

```sh
shop_id=$(docker compose exec -T postgres psql -U postgres -d catalogue -Atq \
  -c "INSERT INTO public.organisations (name) VALUES ('Demo shop') RETURNING id")
curl --fail -H "X-Organisation-ID: $shop_id" http://localhost:8000/products
```

Do not enable development mode on a shared or deployed API: the header is not
authentication. Outside development it is ignored. Future authentication
middleware can set the verified UUID on `request.state.organisation_id`; the
verified shop always takes precedence. Without a shop, listing returns `[]`,
product lookup and stock adjustment return `404`, and creation returns `403`.
`/health` does not require a shop or a database transaction.

Use a dedicated, non-owner `inventory_app` member login in the API's
`CATALOGUE_DATABASE_URL` and `STOCK_DATABASE_URL`, not the migration owner or the RDS
master. Each request opens one transaction per module database and sets
`app.organisation_id` locally in each before querying data.

## Product catalogue

Prices are in pence and include VAT. `POST /products` needs `sku`, `name` and
`price_pence`; `vat_rate` (`standard`, `reduced`, `zero`, `exempt`) defaults to
`standard`. A SKU already used in the shop returns `409`; other shops are
unaffected. `PATCH /products/{sku}` edits `name`, `price_pence`, `vat_rate` or
`archived`.
`GET /products` accepts `sku`, `archived`, `limit` (1–200, default 50) and
`offset`. It lists active products, or archived ones with `archived=true`.

`DELETE /products/{sku}` never loses history. A product that has ever been stocked
is archived and returned with `200`. A product that never has is deleted with its
barcodes and returns `204`. Restore an archived product with `PATCH /products/{sku}` and
`{"archived": false}`.

## Stock

Every stock change is recorded as a movement. `POST /products/{sku}/deliveries` takes
`quantity` (a whole number above zero) and records a `receipt`; zero, negative or non-whole
quantities return `422`. `POST /products/{sku}/stock` takes `delta` (any whole number) and an
optional `reason` (up to 500 characters), kept as the movement's note, for write-offs and
corrections. A delivery or adjustment never takes stock below zero: such a change returns `422`
and records nothing. Only a completed sale can (see Till); `GET /stock/recount` lists the
products whose stock is below zero, with their names, so they can be counted again.

`GET /products/{sku}/stock-history` lists the product's movements newest first, each with
`kind` (`receipt`, `adjustment`, `sale` or `count`), `quantity_change`, `note` and
`created_at`. It accepts `limit` (1–200, default 50) and `offset`, and returns `404` for a
SKU this shop doesn't have.

## Stock takes

A stock take counts stock by scanning. Nothing changes stock until it is completed.
`POST /stock-takes` starts one and returns `201`. A shop can have one open stock take: starting
another returns `409` with the open one's ID in `detail.open_stock_take_id`.

`POST /stock-takes/{id}/scans` takes `scan_id` (a UUID the screen generates once per scan)
and `barcode`. It adds the barcode's `units_per_scan` to that product's count and returns
`scan_id`, `sku`, `units_added` and the running total `counted`. Resending the same `scan_id`
counts once and returns the original result. An unknown barcode returns `404` with
`Unknown barcode`, so the screen can offer to create the product.

`GET /stock-takes/{id}` returns the stock take with each product's count.
`GET /stock-takes/{id}/review` compares each counted product's count with its recorded stock
(`counted`, `recorded`, `difference`) and lists active products not counted yet.

`POST /stock-takes/{id}/complete` sets each counted product to its count plus any sales,
deliveries or adjustments made since it was last scanned, so the till can stay open during the
count: an item counted as 10, then sold once, ends at 9. Products not scanned keep their stock,
or go to zero with `{"full_count": true}`. One `count` movement, linked to the stock take by
`stock_take_id`, is written per product that changes, and the response lists them. Completing
again returns the same result and writes nothing; a cancelled stock take returns `409`.

The back office has a scanning screen at `/back-office/stock-takes`. It captures scanner input
anywhere on the page, queues scans in the browser while offline and sends them in order with
their original `scan_id`, and offers to create the product for an unknown barcode.
`POST /stock-takes/{id}/cancel` cancels it: the counts are kept for reference and stock
doesn't change. Scanning into, or cancelling, a stock take that is no longer open returns
`409`.

## Till

Sales live in the stock database, so a sale's lines and the stock they take out can be written
in one transaction. `POST /sales` opens a sale (`201`, status `open`); a shop can have any
number open, one per till. `GET /sales/{id}` returns it with its lines and `total_pence`, or
`404` for another shop's sale.

`POST /sales/{id}/scans` takes `scan_id` (a UUID the till generates once per scan) and
`barcode`. It adds a line of the barcode's `units_per_scan` units at the product's current
price and VAT rate, which are stored on the line as charged. Resending the same `scan_id`
returns the original line. An unknown barcode returns `404` with `Unknown barcode`; an
archived product, a product with no price, or a sale that is no longer open returns `409`.
Stock doesn't change while a sale is open: it falls when the sale completes (ADR 0006), so a
product with no recorded stock can still be sold.

`POST /sales/{id}/complete` takes `payment_method` (`cash`, `card` or `other`). In one
transaction it records one `sale` movement per line, linked to the sale, takes the units out of
stock (even below zero), and marks the sale `completed`. The response adds `total_pence` and
`vat_totals`: for each VAT rate on the sale, its `gross_pence`, `vat_pence` and `net_pence`. Prices include
VAT, so each line's VAT is its total × rate ÷ (1 + rate), rounded half up to the penny, and the
rate's VAT is the sum of its lines. Completing a completed sale again returns the same result
and writes nothing. A cancelled sale, or one with no lines, returns `409`.

`DELETE /sales/{id}/lines/{line_id}` removes a mis-scanned line from an open sale and returns
the sale without it, so the total drops. The line is kept in the database, marked removed.
`POST /sales/{id}/cancel` cancels an open sale. Neither touches stock, because an open sale
hasn't taken anything out. Both are safe to retry: removing a removed line or cancelling a
cancelled sale returns the same sale. A completed sale can't be cancelled (`409`), and lines
can't be removed once a sale is closed.

`GET /sales/summary?date=2026-03-29` returns the takings for one business day, midnight to
midnight UK time (Europe/London), so the days the clocks change are 23 and 25 hours long. It
has the number of `sales`, the day's `gross_pence`, `vat_pence` and `net_pence`, the same per VAT
rate in `vat_totals`, and the number of sales and gross per payment method in
`payment_totals`. Only completed sales count, without their removed lines. VAT is rounded to
the penny on each line and then added up, so it matches the receipts. Every shop is in the UK
for now; the time zone becomes a shop setting before selling elsewhere.

The back office has a till screen at `/back-office/till`. It captures scanner input anywhere
on the page; the first scan opens a sale, and the basket, total and VAT by rate are drawn from
what the API recorded. Each line has a Remove button, and Cash, Card and Cancel sale close the
sale and clear the screen for the next customer. A reload carries on with the same sale. Card
payments are taken on the separate card terminal for now (ADR 0006 covers integrating it).
Offline tills are out of scope for version 1: if the API can't be reached, the screen says the
sale can't be recorded and nothing is queued.

## Barcodes

A product can have any number of barcodes. `POST /products/{sku}/barcodes`
takes `value` (no spaces, up to 64 characters), `kind` (`gtin`, `internal` or
`supplier`, default `gtin`) and `units_per_scan` (a positive whole number,
default 1). Give a case barcode `units_per_scan: 12` so one scan counts twelve
units. Barcodes are unique within a shop: adding one that another product
already has returns `409` with that product's name in
`detail.product_name`. Other shops can use the same barcode.

`GET /products/{sku}/barcodes` lists a product's barcodes and
`DELETE /products/{sku}/barcodes/{barcode}` removes one (`204`, or `404` if the
product does not have it).

Scanners call `GET /products/by-barcode/{barcode}`. It returns the product and
the barcode's `units_per_scan`, or `404` with `Unknown barcode`. Archived
products are still found, with `product.archived` set, so the caller decides
whether to sell them.

## Importing products from CSV

`POST /products/imports` takes a UTF-8 CSV file (up to 5 MB) as the request body
with `Content-Type: text/csv`, imports it, and returns `201` with the result.

```sh
curl -H "X-Organisation-ID: $shop_id" -H "Content-Type: text/csv" \
  --data-binary @products.csv http://localhost:8000/products/imports
```

The header row needs `sku`, `name` and `price` (pounds with VAT, such as `1.25`
or `£1.25`); `vat_rate` and `barcode` are optional. Header case and spaces don't
matter, so `VAT rate` works. A missing column returns `422` before anything is
imported. Rows with a SKU that already exists update its name, price and VAT rate,
so uploading the same file twice is safe.

The result has the import's `id` and how many products were `created`, `updated`
or `unchanged`; `GET /products/imports/{id}` shows it again. `rejected` lists
each row that was skipped, with its line number (the header is line 1) and
reason: a bad value, a SKU repeated in the file, or a barcode that is already
on another product.
