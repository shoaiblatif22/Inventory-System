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
shop_id=$(docker compose exec -T postgres psql -U postgres -d inventory -Atq \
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
`DATABASE_URL`, not the migration owner or the RDS master. Tenant handlers share
one transaction that sets `app.organisation_id` locally before querying data.

## Product catalogue

Prices are in pence and include VAT. `POST /products` needs `sku`, `name` and
`price_pence`; `vat_rate` (`standard`, `reduced`, `zero`, `exempt`) defaults to
`standard`. A SKU already used in the shop returns `409`; other shops are
unaffected. `PATCH /products/{sku}` edits `name`, `price_pence`, `vat_rate` or
`archived`; sale lines keep the price and VAT rate they were sold at.
`GET /products` accepts `sku`, `archived`, `limit` (1–200, default 50) and
`offset`. It lists active products, or archived ones with `archived=true`.

`DELETE /products/{sku}` never loses history. A product with sale lines, stock
movements or stock-take counts is archived and returned with `200`. A product
with none of those is deleted with its barcodes and quick keys and returns
`204`. Restore an archived product with `PATCH /products/{sku}` and
`{"archived": false}`.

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
with `Content-Type: text/csv`, and returns `202` with the import's `id` straight
away. The worker then imports it in the background.

```sh
curl -H "X-Organisation-ID: $shop_id" -H "Content-Type: text/csv" \
  --data-binary @products.csv http://localhost:8000/products/imports
```

The header row needs `sku`, `name` and `price` (pounds with VAT, such as `1.25`
or `£1.25`); `vat_rate` and `barcode` are optional. Header case and spaces don't
matter, so `VAT rate` works. A missing column returns `422` before anything is
queued. Rows with a SKU that already exists update its name, price and VAT rate,
so uploading the same file twice is safe.

`GET /products/imports/{id}` shows `status` (`pending`, `done` or `failed`) and
how many products were `created`, `updated` or `unchanged`. `rejected` lists
each row that was skipped, with its line number (the header is line 1) and
reason: a bad value, a SKU repeated in the file, or a barcode that is already
on another product.

## Retrying POST requests

Send an optional `Idempotency-Key` header (1–255 characters) on `POST /products`,
`POST /products/{sku}/stock`, `POST /products/{sku}/barcodes` or
`POST /products/imports`. Generate a new key for each intended operation.
If the connection drops, resend the same key, path, and exact request body. The
API replays the original status and JSON body, waiting for the original
transaction if needed. Reusing a key in the same shop with a different path or
body returns `422`. Keys are independent across shops.

The API stores responses for validated, shop-scoped requests, including business
rejections such as an existing SKU. Input validation errors are not stored. If
an unexpected error rolls back the transaction, the retry can perform the work.
The worker deletes keys at least 24 hours old at startup and at midnight UTC.
After deletion a key no longer protects against duplicate work. Without a key,
POST requests behave as before. Scans use `entry_id` instead of this header.
