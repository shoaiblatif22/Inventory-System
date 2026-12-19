"""End-to-end: the till screen (#42) in a real browser, against the API and PostgreSQL. Runs
when Playwright and Chromium are installed; CI installs them (see the browser_context
fixture)."""

import time

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

COLA, CASE, GUM = "5000112637922", "15000112637929", "5000000000002"


@pytest.fixture
def page(browser_context):
    """The till, for a shop selling COLA at 90p (single and case of 12, 7 in stock) and GUM
    at 50p with reduced VAT."""
    api = browser_context.request
    for product, barcodes in (
        ({"sku": "COLA", "name": "Cola", "price_pence": 90, "quantity": 7},
         [{"value": COLA}, {"value": CASE, "units_per_scan": 12}]),
        ({"sku": "GUM", "name": "Gum", "price_pence": 50, "vat_rate": "reduced"},
         [{"value": GUM}]),
    ):
        assert api.post("/products", data=product).ok
        for barcode in barcodes:
            assert api.post(f"/products/{product['sku']}/barcodes", data=barcode).ok
    page = browser_context.new_page()
    page.goto("/back-office/products")
    page.get_by_role("link", name="Till").click()
    page.wait_for_selector("#till")
    return page


def scan(page, barcode):
    """What a keyboard-mode scanner does: a fast burst of keys, then Enter, with no field."""
    page.keyboard.type(barcode, delay=5)
    page.keyboard.press("Enter")


def lines(page):
    return page.locator("#lines tr")


def sale(page):
    sale_id = page.evaluate("localStorage.getItem('till-sale')")
    return page.request.get(f"/sales/{sale_id}").json()


def stock(page, sku):
    return page.request.get(f"/products/{sku}").json()["quantity"]


def test_scan_then_pay_by_card_clears_the_screen(page):
    scan(page, COLA)
    expect(lines(page)).to_have_count(1)

    page.keyboard.type(CASE, delay=5)
    started = time.monotonic()
    page.keyboard.press("Enter")
    expect(lines(page)).to_have_count(2)
    expect(page.locator("#total")).to_have_text("£11.70")
    assert time.monotonic() - started < 0.5  # the line and running total show within 0.5s

    scan(page, GUM)
    expect(page.locator("#total")).to_have_text("£12.20")
    expect(page.locator("#vat")).to_have_text("VAT 5%£0.02VAT 20%£1.95")
    sale_id = page.evaluate("localStorage.getItem('till-sale')")

    page.get_by_role("button", name="Card").click()

    expect(page.locator("#till-status")).to_have_text(
        "Paid £12.20 by card. Ready for the next customer.")
    expect(lines(page)).to_have_count(0)
    expect(page.locator("#total")).to_have_text("£0.00")
    expect(page.get_by_role("button", name="Card")).to_be_disabled()
    paid = page.request.get(f"/sales/{sale_id}").json()
    assert (paid["status"], paid["payment_method"]) == ("completed", "card")
    assert stock(page, "COLA") == 7 - 13

    scan(page, COLA)  # the next customer gets a new sale
    expect(lines(page)).to_have_count(1)
    assert sale(page)["id"] != sale_id


def test_remove_a_line(page):
    scan(page, COLA)
    scan(page, GUM)
    expect(lines(page)).to_have_count(2)

    page.get_by_role("button", name="Remove Gum").click()

    expect(lines(page)).to_have_count(1)
    expect(page.locator("#total")).to_have_text("£0.90")
    assert [line["sku"] for line in sale(page)["lines"]] == ["COLA"]
    page.reload()  # the basket survives a reload
    expect(lines(page)).to_have_count(1)
    expect(page.locator("#total")).to_have_text("£0.90")


def test_cancel_the_sale(page):
    scan(page, COLA)
    expect(lines(page)).to_have_count(1)
    sale_id = page.evaluate("localStorage.getItem('till-sale')")

    page.get_by_role("button", name="Cancel sale").click()

    expect(page.locator("#till-status")).to_have_text("Sale cancelled. Ready for the next customer.")
    expect(lines(page)).to_have_count(0)
    assert page.request.get(f"/sales/{sale_id}").json()["status"] == "cancelled"
    assert stock(page, "COLA") == 7


def test_unknown_barcode_is_flagged(page):
    scan(page, "9999999999994")

    status = page.locator("#till-status")
    expect(status).to_have_class("scan-status unknown")
    expect(status).to_have_text("Unknown barcode 9999999999994")
    expect(lines(page)).to_have_count(0)


def test_says_clearly_when_the_api_cannot_be_reached(page):
    scan(page, COLA)
    expect(lines(page)).to_have_count(1)

    page.context.set_offline(True)
    scan(page, GUM)

    status = page.locator("#till-status")
    expect(status).to_have_class("scan-status offline")
    expect(status).to_contain_text("sale can't be recorded")
    page.context.set_offline(False)
    scan(page, GUM)
    expect(lines(page)).to_have_count(2)
    expect(status).to_have_class("scan-status ok")
