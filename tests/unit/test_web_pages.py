"""Back office pages against in-memory services: no PostgreSQL needed."""

from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.modules.catalogue.service import (
    Barcode,
    BarcodeService,
    ImportService,
    ImportStatus,
    NewProduct,
    Product,
    ProductImport,
    RejectedRow,
    ScannedProduct,
    VatRate,
)
from app.modules.stock.service import ProductService
from app.web import controller
from tests.fakes import InMemoryProductStore


class InMemoryBarcodeStore:
    def __init__(self, products: InMemoryProductStore) -> None:
        self._products = products
        self._ids: dict[UUID, str] = {}
        self._owners: dict[str, str] = {}  # barcode -> SKU

    def product_id(self, sku: str) -> UUID | None:
        if not self._products.get(sku):
            return None
        found = next((key for key, value in self._ids.items() if value == sku), uuid4())
        self._ids[found] = sku
        return found

    def add(self, product_id: UUID, barcode: Barcode) -> bool:
        if barcode.value in self._owners:
            return False
        self._owners[barcode.value] = self._ids[product_id]
        return True

    def owner_name(self, value: str) -> str | None:
        product = self._products.get(self._owners[value])
        return product.name if product else None

    def list_for(self, product_id: UUID) -> list[Barcode]:
        sku = self._ids[product_id]
        return [Barcode(value=value) for value, owner in self._owners.items() if owner == sku]

    def remove(self, product_id: UUID, value: str) -> bool:
        if self._owners.get(value) != self._ids[product_id]:
            return False
        del self._owners[value]
        return True

    def lookup(self, value: str) -> ScannedProduct | None:
        return None


class InMemoryImportStore:
    def __init__(self) -> None:
        self.imports: dict[UUID, ProductImport] = {}

    def start(self, source: str) -> ProductImport | None:
        started = ProductImport(id=uuid4(), status=ImportStatus.PENDING)
        self.imports[started.id] = started
        return started

    def get(self, import_id: UUID) -> ProductImport | None:
        return self.imports.get(import_id)


@pytest.fixture
def stores():
    products = InMemoryProductStore()
    service = ProductService(products)
    service.create(NewProduct(sku="COLA-330", name="Cola 330ml can", price_pence=90, quantity=48))
    service.create(NewProduct(
        sku="TEA-80", name="Tea bags x80", price_pence=275, vat_rate=VatRate.ZERO, quantity=8,
    ))
    service.create(Product(sku="OLD-1", name="Old stock", price_pence=10, archived=True))
    return products, InMemoryBarcodeStore(products), InMemoryImportStore()


@pytest.fixture
def client(stores):
    products, barcodes, imports = stores
    api = FastAPI()
    api.include_router(controller.create_router(
        lambda: ProductService(products), lambda: BarcodeService(barcodes),
        lambda: ImportService(imports),  # type: ignore[arg-type]
    ))
    api.mount("/static", controller.static_files, name="static")
    return TestClient(api, follow_redirects=False)


def test_home_redirects_to_products(client):
    response = client.get("/")
    assert response.status_code == 303
    assert response.headers["location"] == "/back-office/products"


def test_products_page_lists_active_products_with_low_stock_marked(client):
    page = client.get("/back-office/products").text
    assert "Cola 330ml can" in page and "£0.90" in page
    assert '<span class="low">8</span>' in page
    assert "Old stock" not in page
    assert 'href="/static/app.css"' in page and 'src="/static/htmx.min.js"' in page


@pytest.mark.parametrize(("show", "names"), [
    ("archived", {"Old stock"}), ("all", {"Old stock", "Cola 330ml can", "Tea bags x80"}),
])
def test_products_page_filters_by_status(client, show, names):
    page = client.get("/back-office/products", params={"show": show}).text
    assert {n for n in ("Old stock", "Cola 330ml can", "Tea bags x80") if n in page} == names


def test_search_matches_sku_or_name_ignoring_case(client):
    page = client.get("/back-office/products", params={"q": "tea"}).text
    assert "Tea bags x80" in page and "Cola 330ml can" not in page
    assert "No active products match" in client.get(
        "/back-office/products", params={"q": "nothing"}).text


def test_add_stock_from_list_redirects_with_message(client, stores):
    response = client.post("/back-office/products/TEA-80/stock", data={"quantity": "24"})
    assert response.status_code == 303
    assert response.headers["location"].startswith("/back-office/products?message=Added+24")
    assert stores[0].get("TEA-80").quantity == 32


@pytest.mark.parametrize("quantity", ["0", "-3", "two", ""])
def test_add_stock_rejects_non_positive_quantity(client, stores, quantity):
    response = client.post("/back-office/products/TEA-80/stock", data={"quantity": quantity})
    assert response.status_code == 303
    assert "add=TEA-80" in response.headers["location"]
    assert stores[0].get("TEA-80").quantity == 8


def test_archive_and_restore_keep_the_product(client, stores):
    client.post("/back-office/products/COLA-330/archive", data={"archived": "true"})
    assert stores[0].get("COLA-330").archived
    response = client.post(
        "/back-office/products/COLA-330/archive", data={"archived": "false", "return_to": "detail"},
    )
    assert response.headers["location"].startswith("/back-office/products/COLA-330?")
    assert not stores[0].get("COLA-330").archived


def test_product_page_shows_form_and_unknown_sku_is_404(client):
    page = client.get("/back-office/products/TEA-80").text
    assert 'value="Tea bags x80"' in page and 'value="2.75"' in page
    assert 'value="zero" checked' in page
    assert client.get("/back-office/products/NOPE").status_code == 404


def test_save_product_converts_pounds_to_pence(client, stores):
    response = client.post("/back-office/products/TEA-80", data={
        "name": "Tea bags x80", "price": "£2.95", "vat_rate": "standard",
    })
    assert response.status_code == 303
    saved = stores[0].get("TEA-80")
    assert (saved.price_pence, saved.vat_rate) == (295, VatRate.STANDARD)


def test_save_product_shows_errors_and_keeps_input(client, stores):
    response = client.post("/back-office/products/TEA-80", data={
        "name": " ", "price": "1.234", "vat_rate": "standard",
    })
    assert response.status_code == 422
    assert "Enter a name." in response.text and "Enter a price in pounds" in response.text
    assert 'value="1.234"' in response.text
    assert stores[0].get("TEA-80").price_pence == 275


def test_barcodes_can_be_added_and_removed(client):
    assert client.post(
        "/back-office/products/COLA-330/barcodes", data={"value": "5000112546415"},
    ).status_code == 303
    assert "5000112546415" in client.get("/back-office/products/COLA-330").text

    clash = client.post("/back-office/products/TEA-80/barcodes", data={"value": "5000112546415"})
    assert clash.status_code == 422
    assert "already on Cola 330ml can" in clash.text

    assert client.post(
        "/back-office/products/COLA-330/barcodes/5000112546415/remove",
    ).status_code == 303
    assert "5000112546415" not in client.get("/back-office/products/COLA-330").text


def test_barcode_with_spaces_is_rejected(client):
    response = client.post("/back-office/products/COLA-330/barcodes", data={"value": "50 00"})
    assert response.status_code == 422
    assert "no spaces" in response.text


def test_import_starts_and_redirects_to_its_progress_page(client, stores):
    csv = b"sku,name,price\nCOLA-330,Cola,0.90\n"
    response = client.post("/back-office/imports", files={"file": ("p.csv", csv, "text/csv")})
    assert response.status_code == 303
    [started] = stores[2].imports
    assert response.headers["location"] == f"/back-office/imports/{started}"
    assert 'hx-trigger="every 1s"' in client.get(response.headers["location"]).text


@pytest.mark.parametrize(("body", "error"), [
    (b"sku,price\nA,1\n", "Missing columns: name"),
    ("sku,name,price\n".encode("utf-16"), "isn&#39;t UTF-8"),
    (b"", "Choose a CSV file"),
])
def test_import_errors_are_shown_on_the_form(client, body, error):
    response = client.post("/back-office/imports", files={"file": ("p.csv", body, "text/csv")})
    assert response.status_code == 422
    assert error in response.text


def test_finished_import_shows_counts_and_row_errors(client, stores):
    done = ProductImport(
        id=uuid4(), status=ImportStatus.DONE, created=9, updated=5,
        rejected=[RejectedRow(line=6, reason="price: Input should be a valid decimal")],
    )
    stores[2].imports[done.id] = done
    page = client.get(f"/back-office/imports/{done.id}").text
    assert "Imported with 1 error" in page and "9 new, 5 updated" in page
    assert "valid decimal" in page and "every 1s" not in page
    assert client.get(f"/back-office/imports/{uuid4()}").status_code == 404
