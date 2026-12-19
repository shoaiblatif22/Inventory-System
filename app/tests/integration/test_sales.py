"""Till sales (#37) through the API, against real PostgreSQL."""

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.__main__ import app
from app.tests.integration.database import connect

COLA, CASE = "5000112637922", "15000112637929"


@pytest.fixture
def api(shop_api):
    """A client and two shops. Shop A sells COLA at 90p (single and case of 12) with 7 in
    stock, and GUM at 50p (reduced VAT) with none."""
    shop_a = {"X-Organisation-ID": str(shop_api[0])}
    shop_b = {"X-Organisation-ID": str(shop_api[1])}
    with TestClient(app) as client:
        for product, barcodes in (
            ({"sku": "COLA", "name": "Cola", "price_pence": 90, "quantity": 7},
             [{"value": COLA}, {"value": CASE, "units_per_scan": 12}]),
            ({"sku": "GUM", "name": "Gum", "price_pence": 50, "vat_rate": "reduced"},
             [{"value": "5000000000002"}]),
        ):
            assert client.post("/products", headers=shop_a, json=product).status_code == 201
            for barcode in barcodes:
                assert client.post(f"/products/{product['sku']}/barcodes", headers=shop_a,
                                   json=barcode).status_code == 201
        yield client, shop_a, shop_b


def scan(client, shop, sale_id, barcode=COLA, scan_id=None):
    body = {"scan_id": str(scan_id or uuid4()), "barcode": barcode}
    return client.post(f"/sales/{sale_id}/scans", headers=shop, json=body)


def test_open_a_sale(api):
    client, shop_a, shop_b = api

    opened = client.post("/sales", headers=shop_a)
    another = client.post("/sales", headers=shop_a)  # a second till can open its own

    assert opened.status_code == 201
    assert opened.json()["status"] == "open" and opened.json()["closed_at"] is None
    assert another.status_code == 201 and another.json()["id"] != opened.json()["id"]
    sale = opened.json()["id"]
    assert client.get(f"/sales/{sale}", headers=shop_a).json() == opened.json()
    assert client.get(f"/sales/{sale}", headers=shop_b).status_code == 404
    assert client.get(f"/sales/{uuid4()}", headers=shop_a).status_code == 404
    assert client.post("/sales").status_code == 403  # no shop


def test_scan_adds_a_line_at_the_current_price_without_touching_stock(api):
    client, shop_a, _ = api
    sale = client.post("/sales", headers=shop_a).json()["id"]

    single = scan(client, shop_a, sale)
    case = scan(client, shop_a, sale, barcode=CASE)
    gum = scan(client, shop_a, sale, barcode="5000000000002")  # 0 in stock: still sold

    assert single.status_code == 200
    assert {k: v for k, v in single.json().items() if k not in ("id", "scan_id")} == {
        "sku": "COLA", "name": "Cola", "units": 1, "unit_price_pence": 90,
        "vat_rate": "standard", "line_total_pence": 90,
    }
    assert (case.json()["units"], case.json()["line_total_pence"]) == (12, 1080)
    assert (gum.status_code, gum.json()["vat_rate"]) == (200, "reduced")
    basket = client.get(f"/sales/{sale}", headers=shop_a).json()
    assert [line["sku"] for line in basket["lines"]] == ["COLA", "COLA", "GUM"]
    assert basket["total_pence"] == 90 + 1080 + 50
    assert client.get("/products/COLA", headers=shop_a).json()["quantity"] == 7  # ADR 0006


def test_a_retried_scan_adds_one_line_and_returns_the_original(api):
    client, shop_a, _ = api
    sale = client.post("/sales", headers=shop_a).json()["id"]
    scan_id = uuid4()

    original = scan(client, shop_a, sale, scan_id=scan_id)
    retried = scan(client, shop_a, sale, scan_id=scan_id)

    assert retried.status_code == 200 and retried.json() == original.json()
    assert len(client.get(f"/sales/{sale}", headers=shop_a).json()["lines"]) == 1


def test_a_later_price_change_leaves_the_line_as_charged(api):
    client, shop_a, _ = api
    sale = client.post("/sales", headers=shop_a).json()["id"]
    scan(client, shop_a, sale)

    client.patch("/products/COLA", headers=shop_a, json={"price_pence": 120, "vat_rate": "zero"})

    line = client.get(f"/sales/{sale}", headers=shop_a).json()["lines"][0]
    assert (line["unit_price_pence"], line["vat_rate"]) == (90, "standard")
    assert scan(client, shop_a, sale).json()["unit_price_pence"] == 120  # new scans: new price


def test_archived_or_unknown_products_add_no_line(api):
    client, shop_a, shop_b = api
    sale = client.post("/sales", headers=shop_a).json()["id"]
    client.patch("/products/GUM", headers=shop_a, json={"archived": True})

    archived = scan(client, shop_a, sale, barcode="5000000000002")
    unknown = scan(client, shop_a, sale, barcode="0000000000000")

    assert archived.status_code == 409 and "archived" in archived.json()["detail"]
    assert unknown.status_code == 404 and unknown.json()["detail"] == "Unknown barcode"
    assert client.get(f"/sales/{sale}", headers=shop_a).json()["lines"] == []
    assert scan(client, shop_a, uuid4()).status_code == 404
    assert scan(client, shop_b, sale).status_code == 404  # shop B has no such barcode


@pytest.mark.parametrize("body", [{}, {"scan_id": "x", "barcode": COLA},
                                  {"scan_id": str(uuid4()), "barcode": ""}])
def test_scan_body_is_validated(api, body):
    client, shop_a, _ = api
    sale = client.post("/sales", headers=shop_a).json()["id"]
    assert client.post(f"/sales/{sale}/scans", headers=shop_a, json=body).status_code == 422


def complete(client, shop, sale_id, method="cash"):
    return client.post(f"/sales/{sale_id}/complete", headers=shop,
                       json={"payment_method": method})


def test_completion_takes_each_line_out_of_stock_and_records_payment(api, migrated_dbs):
    client, shop_a, _ = api
    sale = client.post("/sales", headers=shop_a).json()["id"]
    scan(client, shop_a, sale)  # COLA x1 at 90p, standard VAT
    scan(client, shop_a, sale, barcode=CASE)  # COLA x12 at 90p
    scan(client, shop_a, sale, barcode="5000000000002")  # GUM x1 at 50p, reduced VAT

    completed = complete(client, shop_a, sale, "card")

    assert completed.status_code == 200
    body = completed.json()
    assert (body["status"], body["payment_method"]) == ("completed", "card")
    assert body["closed_at"] and body["total_pence"] == 1220
    # VAT per line, to the penny: 90 -> 15, 1080 -> 180; 50 at 5% -> 2.38 -> 2
    assert body["vat_totals"] == [
        {"vat_rate": "reduced", "gross_pence": 50, "vat_pence": 2, "net_pence": 48},
        {"vat_rate": "standard", "gross_pence": 1170, "vat_pence": 195, "net_pence": 975},
    ]
    assert client.get("/products/COLA", headers=shop_a).json()["quantity"] == 7 - 13
    assert client.get("/products/GUM", headers=shop_a).json()["quantity"] == -1
    with connect(migrated_dbs["stock"]) as conn:
        moves = conn.execute("SELECT sku, quantity_change, sale_id::text FROM stock_movements "
                             "WHERE kind = 'sale' ORDER BY sku, quantity_change").fetchall()
    assert moves == [("COLA", -12, sale), ("COLA", -1, sale), ("GUM", -1, sale)]


def test_products_sold_below_zero_go_on_the_recount_list(api):
    client, shop_a, shop_b = api
    sale = client.post("/sales", headers=shop_a).json()["id"]
    scan(client, shop_a, sale, barcode="5000000000002")  # GUM: none recorded
    scan(client, shop_a, sale)  # COLA: 7 recorded, so it stays above zero
    complete(client, shop_a, sale)

    assert client.get("/stock/recount", headers=shop_a).json() == [
        {"sku": "GUM", "name": "Gum", "quantity": -1},
    ]
    assert client.get("/stock/recount", headers=shop_b).json() == []
    # A delivery to a product below zero still works, and takes it off the list.
    assert client.post("/products/GUM/deliveries", headers=shop_a,
                       json={"quantity": 3}).json()["quantity"] == 2
    assert client.get("/stock/recount", headers=shop_a).json() == []


def test_completing_twice_returns_the_same_sale_and_writes_nothing(api, migrated_dbs):
    client, shop_a, _ = api
    sale = client.post("/sales", headers=shop_a).json()["id"]
    scan(client, shop_a, sale)

    first = complete(client, shop_a, sale, "cash").json()
    second = complete(client, shop_a, sale, "card")

    assert second.status_code == 200 and second.json() == first
    assert client.get("/products/COLA", headers=shop_a).json()["quantity"] == 6
    with connect(migrated_dbs["stock"]) as conn:
        assert conn.execute("SELECT count(*) FROM stock_movements WHERE kind = 'sale'"
                            ).fetchone()[0] == 1
    assert scan(client, shop_a, sale).status_code == 409  # a completed sale takes no scans


def test_empty_unknown_or_invalid_completion(api):
    client, shop_a, shop_b = api
    sale = client.post("/sales", headers=shop_a).json()["id"]

    assert complete(client, shop_a, sale).status_code == 409  # no items
    assert complete(client, shop_a, uuid4()).status_code == 404
    assert complete(client, shop_b, sale).status_code == 404
    assert complete(client, shop_a, sale, "cheque").status_code == 422


def remove(client, shop, sale_id, line_id):
    return client.delete(f"/sales/{sale_id}/lines/{line_id}", headers=shop)


def cancel(client, shop, sale_id):
    return client.post(f"/sales/{sale_id}/cancel", headers=shop)


def test_removing_a_line_drops_it_from_the_basket_and_total(api, migrated_dbs):
    client, shop_a, shop_b = api
    sale = client.post("/sales", headers=shop_a).json()["id"]
    kept = scan(client, shop_a, sale).json()
    wrong = scan(client, shop_a, sale, barcode=CASE).json()

    removed = remove(client, shop_a, sale, wrong["id"])
    again = remove(client, shop_a, sale, wrong["id"])

    assert removed.status_code == 200
    assert [line["id"] for line in removed.json()["lines"]] == [kept["id"]]
    assert removed.json()["total_pence"] == 90
    assert again.status_code == 200 and again.json() == removed.json()
    assert client.get(f"/sales/{sale}", headers=shop_a).json() == removed.json()
    assert client.get("/products/COLA", headers=shop_a).json()["quantity"] == 7
    assert remove(client, shop_a, sale, uuid4()).status_code == 404
    assert remove(client, shop_b, sale, kept["id"]).status_code == 404

    # Completion takes only the remaining line out of stock.
    assert complete(client, shop_a, sale).json()["total_pence"] == 90
    assert client.get("/products/COLA", headers=shop_a).json()["quantity"] == 6
    assert remove(client, shop_a, sale, kept["id"]).status_code == 409
    with connect(migrated_dbs["stock"]) as conn:
        assert conn.execute("SELECT count(*) FROM sale_lines WHERE removed_at IS NOT NULL"
                            ).fetchone()[0] == 1  # kept for the record


def test_cancelling_twice_returns_the_same_sale_and_leaves_stock_alone(api, migrated_dbs):
    client, shop_a, shop_b = api
    sale = client.post("/sales", headers=shop_a).json()["id"]
    line = scan(client, shop_a, sale).json()

    first = cancel(client, shop_a, sale)
    second = cancel(client, shop_a, sale)

    assert first.status_code == 200
    assert first.json()["status"] == "cancelled" and first.json()["closed_at"]
    assert second.status_code == 200 and second.json() == first.json()
    assert client.get("/products/COLA", headers=shop_a).json()["quantity"] == 7
    with connect(migrated_dbs["stock"]) as conn:
        assert conn.execute("SELECT count(*) FROM stock_movements").fetchone()[0] == 1  # opening
    assert scan(client, shop_a, sale).status_code == 409
    assert remove(client, shop_a, sale, line["id"]).status_code == 409
    assert complete(client, shop_a, sale).status_code == 409
    assert cancel(client, shop_b, sale).status_code == 404
    assert cancel(client, shop_a, uuid4()).status_code == 404


def test_a_completed_sale_cannot_be_cancelled(api):
    client, shop_a, _ = api
    sale = client.post("/sales", headers=shop_a).json()["id"]
    scan(client, shop_a, sale)
    complete(client, shop_a, sale)

    refused = cancel(client, shop_a, sale)

    assert refused.status_code == 409 and refused.json()["detail"] == "Sale was completed"
    assert client.get(f"/sales/{sale}", headers=shop_a).json()["status"] == "completed"


def sell(client, shop, barcodes, method="cash"):
    sale = client.post("/sales", headers=shop).json()["id"]
    for barcode in barcodes:
        scan(client, shop, sale, barcode=barcode)
    assert complete(client, shop, sale, method).status_code == 200
    return sale


def closed_at(migrated_dbs, times):
    """Move completed sales to the given UTC times, as if they had been sold then."""
    with connect(migrated_dbs["stock"]) as conn:
        for sale, at in times.items():
            conn.execute("UPDATE sales SET closed_at = %s WHERE id = %s", (at, sale))


def summary(client, shop, day):
    return client.get("/sales/summary", headers=shop, params={"date": day})


def test_daily_summary_runs_midnight_to_midnight_uk_time_when_the_clocks_go_forward(
    api, migrated_dbs,
):
    client, shop_a, shop_b = api
    gum = "5000000000002"
    # 29 March 2026: clocks go forward at 01:00 UTC, so the UK day is 00:00Z to 23:00Z.
    early = sell(client, shop_a, [COLA, gum, gum], "cash")  # 00:30 GMT
    late = sell(client, shop_a, [CASE], "card")  # 23:30 BST, still the 29th
    next_day = sell(client, shop_a, [COLA], "card")  # 00:30 BST on the 30th
    day_before = sell(client, shop_a, [COLA], "cash")  # 23:59 GMT on the 28th
    removed = client.post("/sales", headers=shop_a).json()["id"]
    line = scan(client, shop_a, removed, barcode=CASE).json()["id"]
    scan(client, shop_a, removed)
    client.delete(f"/sales/{removed}/lines/{line}", headers=shop_a)
    complete(client, shop_a, removed, "other")  # only the single COLA counts
    cancelled = client.post("/sales", headers=shop_a).json()["id"]
    scan(client, shop_a, cancelled)
    client.post(f"/sales/{cancelled}/cancel", headers=shop_a)
    closed_at(migrated_dbs, {
        early: "2026-03-29T00:30Z", late: "2026-03-29T22:30Z", next_day: "2026-03-29T23:30Z",
        day_before: "2026-03-28T23:59Z", removed: "2026-03-29T12:00Z",
        cancelled: "2026-03-29T12:00Z",
    })

    response = summary(client, shop_a, "2026-03-29")

    assert response.status_code == 200
    assert response.json() == {
        "business_date": "2026-03-29",
        "time_zone": "Europe/London",
        "sales": 3,
        "gross_pence": 90 + 100 + 1080 + 90,
        "vat_pence": 4 + 15 + 180 + 15,
        "net_pence": 1360 - 214,
        "vat_totals": [
            # Two 50p gum lines: 2.38p of VAT each, rounded per line to 2p, so 4p, not 5p.
            {"vat_rate": "reduced", "gross_pence": 100, "vat_pence": 4, "net_pence": 96},
            {"vat_rate": "standard", "gross_pence": 1260, "vat_pence": 210, "net_pence": 1050},
        ],
        "payment_totals": [
            {"payment_method": "card", "sales": 1, "gross_pence": 1080},
            {"payment_method": "cash", "sales": 1, "gross_pence": 190},
            {"payment_method": "other", "sales": 1, "gross_pence": 90},
        ],
    }
    assert summary(client, shop_a, "2026-03-30").json()["gross_pence"] == 90
    assert summary(client, shop_a, "2026-03-28").json()["gross_pence"] == 90
    assert summary(client, shop_b, "2026-03-29").json()["sales"] == 0


def test_daily_summary_when_the_clocks_go_back_is_25_hours(api, migrated_dbs):
    client, shop_a, _ = api
    # 25 October 2026: clocks go back at 01:00 UTC, so the UK day is 24 Oct 23:00Z to 26 Oct 00:00Z.
    first = sell(client, shop_a, [COLA])  # 00:30 BST on the 25th
    last = sell(client, shop_a, [COLA])  # 23:30 GMT on the 25th
    before = sell(client, shop_a, [COLA])  # 23:30 BST on the 24th
    closed_at(migrated_dbs, {
        first: "2026-10-24T23:30Z", last: "2026-10-25T23:30Z", before: "2026-10-24T22:30Z",
    })

    assert summary(client, shop_a, "2026-10-25").json()["sales"] == 2
    assert summary(client, shop_a, "2026-10-24").json()["sales"] == 1


def test_an_empty_day_and_a_bad_date(api):
    client, shop_a, _ = api

    empty = summary(client, shop_a, "2026-01-01").json()

    assert (empty["sales"], empty["gross_pence"], empty["vat_totals"],
            empty["payment_totals"]) == (0, 0, [], [])
    assert summary(client, shop_a, "29-03-2026").status_code == 422
    assert client.get("/sales/summary", headers=shop_a).status_code == 422
