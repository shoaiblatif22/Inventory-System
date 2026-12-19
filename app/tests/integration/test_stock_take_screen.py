"""End-to-end: the stock-take scanning screen (#36) in a real browser, against the API and
PostgreSQL. Runs when Playwright and Chromium are installed (`python -m playwright install
chromium`); CI installs them. PLAYWRIGHT_CHROMIUM_PATH points at another Chromium binary."""

import os
import socket
import threading
import time

import pytest
import uvicorn

from app.__main__ import app

sync_api = pytest.importorskip("playwright.sync_api")

SINGLE, CASE, UNKNOWN = "5000112637922", "15000112637929", "9999999999994"


@pytest.fixture
def server(shop_api, monkeypatch):
    """The app on a free local port, with the first test shop as the development shop."""
    monkeypatch.setenv("DEV_ORGANISATION_ID", str(shop_api[0]))
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    running = uvicorn.Server(config)
    thread = threading.Thread(target=running.run, daemon=True)
    thread.start()
    while not running.started:
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    running.should_exit = True
    thread.join(timeout=10)


@pytest.fixture
def page(server):
    with sync_api.sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            executable_path=os.environ.get("PLAYWRIGHT_CHROMIUM_PATH") or None,
        )
        context = browser.new_context(base_url=server)
        api = context.request
        assert api.post("/products", data={"sku": "COLA", "name": "Cola", "price_pence": 90}).ok
        for barcode in ({"value": SINGLE}, {"value": CASE, "units_per_scan": 12}):
            assert api.post("/products/COLA/barcodes", data=barcode).ok
        page = context.new_page()
        page.goto("/back-office/stock-takes")
        page.get_by_role("button", name="Start or resume stock take").click()
        page.wait_for_selector("#scan-screen")
        yield page
        browser.close()


def scan(page, barcode):
    """What a keyboard-mode scanner does: a fast burst of keys, then Enter, with no field."""
    page.keyboard.type(barcode, delay=5)
    page.keyboard.press("Enter")


def counted(page):
    return page.locator('#counts tr[data-sku="COLA"] td.num')


def stock_take_counts(page):
    take = page.locator("#scan-screen").get_attribute("data-stock-take-id")
    return page.request.get(f"/stock-takes/{take}").json()["counts"]


def test_scans_are_captured_without_a_field_and_counted(page):
    scan(page, SINGLE)
    sync_api.expect(counted(page)).to_have_text("1")
    scan(page, CASE)
    scan(page, SINGLE)

    sync_api.expect(counted(page)).to_have_text("14")
    sync_api.expect(page.locator("#scan-status")).to_have_class("scan-status ok")
    assert stock_take_counts(page) == [{"sku": "COLA", "counted": 14}]


def test_offline_scans_queue_and_replaying_them_does_not_double_count(page):
    scan(page, SINGLE)
    sync_api.expect(counted(page)).to_have_text("1")

    page.context.set_offline(True)
    for barcode in (SINGLE, CASE, SINGLE):
        scan(page, barcode)
    sync_api.expect(page.locator("#scan-queue")).to_have_text("3")
    sync_api.expect(page.locator("#scan-status")).to_have_class("scan-status offline")

    # Replay the same queue twice: once from a reload while still queued, once online.
    take = page.locator("#scan-screen").get_attribute("data-stock-take-id")
    queued = page.evaluate(f"localStorage.getItem('stock-take-queue:{take}')")
    page.context.set_offline(False)
    sync_api.expect(page.locator("#scan-queue")).to_have_text("0", timeout=10_000)
    sync_api.expect(counted(page)).to_have_text("15")
    page.evaluate(f"localStorage.setItem('stock-take-queue:{take}', {queued!r})")
    page.reload()
    sync_api.expect(page.locator("#scan-queue")).to_have_text("0", timeout=10_000)

    assert stock_take_counts(page) == [{"sku": "COLA", "counted": 15}]


def test_unknown_barcode_is_flagged_and_can_be_created_and_counted(page):
    scan(page, UNKNOWN)

    status = page.locator("#scan-status")
    sync_api.expect(status).to_have_class("scan-status unknown")
    sync_api.expect(status).to_contain_text(UNKNOWN)
    form = page.locator("#create-product")
    sync_api.expect(form).to_be_visible()
    form.get_by_label("SKU").fill("TEA")
    form.get_by_label("Name").fill("Tea")
    form.get_by_label("Price (pence)").fill("250")
    form.get_by_role("button", name="Create and count it").click()

    sync_api.expect(page.locator('#counts tr[data-sku="TEA"] td.num')).to_have_text("1")
    sync_api.expect(form).to_be_hidden()
    assert page.request.get("/products/TEA").json()["name"] == "Tea"
