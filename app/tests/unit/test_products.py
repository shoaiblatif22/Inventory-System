import pytest
from pydantic import ValidationError

from app.modules.catalogue.service import (
    Barcode,
    NewProduct,
    Product,
    ProductChanges,
    UnknownBarcodeError,
    VatRate,
)
from app.modules.stock.service import (
    DuplicateSKUError,
    InsufficientStockError,
    ProductNotFoundError,
)
from app.tests.fakes import (
    InMemoryBarcodeStore,
    InMemoryProductStore,
    InMemoryStockStore,
    product_service,
)


@pytest.fixture
def service():
    return product_service(InMemoryProductStore(), InMemoryStockStore())


def test_create_and_get_product_with_default_quantity(service):
    product = Product(sku="ABC-1", name="Widget")

    assert service.create(product) == product
    assert service.get("ABC-1") == product
    assert product.quantity == 0


def test_product_snapshot_cannot_write_quantity_outside_stock_service(service):
    snapshot = service.create(Product(sku="ABC-1", name="Widget", quantity=5))

    with pytest.raises(ValidationError, match="Instance is frozen"):
        snapshot.quantity = 8

    assert service.get("ABC-1").quantity == 5


def test_duplicate_sku_does_not_replace_product(service):
    original = service.create(Product(sku="ABC-1", name="Widget", quantity=5))

    with pytest.raises(DuplicateSKUError):
        service.create(Product(sku="ABC-1", name="Replacement"))

    assert service.get("ABC-1") == original


def test_list_all_is_sorted_by_sku(service):
    assert service.list_all() == []
    last = service.create(Product(sku="XYZ", name="Widget"))
    first = service.create(Product(sku="ABC-1", name="Widget"))

    assert service.list_all() == [first, last]


def test_unknown_sku_cannot_be_read_or_adjusted(service):
    with pytest.raises(KeyError):
        service.get("XYZ")
    with pytest.raises(KeyError):
        service.adjust_stock("XYZ", 1)

    assert service.list_all() == []


def test_product_defaults_to_standard_vat_and_not_archived():
    product = Product(sku="ABC-1", name="Widget")

    assert product.vat_rate == VatRate.STANDARD
    assert product.archived is False


def test_new_product_requires_price_in_pence():
    with pytest.raises(ValidationError, match="price_pence"):
        NewProduct(sku="ABC-1", name="Widget")


@pytest.mark.parametrize("price_pence", [-1, 1.5, "5", True])
def test_new_product_rejects_invalid_price(price_pence):
    with pytest.raises(ValidationError):
        NewProduct(sku="ABC-1", name="Widget", price_pence=price_pence)


def test_update_changes_only_given_fields(service):
    service.create(Product(sku="ABC-1", name="Widget", quantity=5, price_pence=100))

    updated = service.update("ABC-1", ProductChanges(price_pence=200, vat_rate=VatRate.ZERO))

    assert updated == Product(
        sku="ABC-1", name="Widget", quantity=5, price_pence=200, vat_rate=VatRate.ZERO,
    )
    assert service.get("ABC-1") == updated


def test_update_unknown_sku_raises_key_error(service):
    with pytest.raises(KeyError):
        service.update("XYZ", ProductChanges(price_pence=1))


def test_product_changes_rejects_unknown_fields():
    with pytest.raises(ValidationError):
        ProductChanges(quantity=3)


def test_list_all_paginates_after_sorting(service):
    for sku in ("C", "A", "B"):
        service.create(Product(sku=sku, name="Widget"))

    page = service.list_all(limit=1, offset=1)

    assert [product.sku for product in page] == ["B"]


def test_list_all_filters_by_sku_and_archived_status(service):
    service.create(Product(sku="A", name="Widget"))
    service.create(Product(sku="B", name="Widget", archived=True))

    assert [p.sku for p in service.list_all(sku="A")] == ["A"]
    assert [p.sku for p in service.list_all(archived=True)] == ["B"]
    assert [p.sku for p in service.list_all(archived=False)] == ["A"]


def test_create_rejects_negative_quantity():
    with pytest.raises(ValidationError):
        NewProduct(sku="ABC-1", name="Widget", price_pence=100, quantity=-1)


@pytest.mark.parametrize(("delta", "quantity"), [(2, 7), (-2, 3), (-5, 0), (0, 5)])
def test_adjust_stock_returns_and_stores_updated_product(service, delta, quantity):
    service.create(Product(sku="ABC-1", name="Widget", quantity=5))

    updated = service.adjust_stock("ABC-1", delta)

    assert updated == Product(sku="ABC-1", name="Widget", quantity=quantity)
    assert service.get("ABC-1") == updated


def test_adjust_stock_rejects_negative_result_without_mutating_product(service):
    original = service.create(Product(sku="ABC-1", name="Widget", quantity=3))

    with pytest.raises(InsufficientStockError):
        service.adjust_stock("ABC-1", -4)

    assert service.get("ABC-1") == original


def test_retire_archives_product_that_was_ever_stocked(service):
    service.create(Product(sku="SOLD", name="Sold", quantity=1))
    service.adjust_stock("SOLD", -1)

    retired = service.retire("SOLD")

    assert retired is not None and retired.archived
    assert service.get("SOLD").archived


def test_retire_deletes_product_never_stocked(service):
    service.create(Product(sku="UNUSED", name="Unused"))

    assert service.retire("UNUSED") is None
    with pytest.raises(ProductNotFoundError):
        service.get("UNUSED")


def test_retire_unknown_product_is_not_found(service):
    with pytest.raises(ProductNotFoundError):
        service.retire("NOPE")


def test_adjusting_unstocked_product_starts_from_zero(service):
    service.create(Product(sku="NEW", name="New"))

    with pytest.raises(InsufficientStockError):
        service.adjust_stock("NEW", -1)
    assert service.adjust_stock("NEW", 3).quantity == 3


def test_barcode_lookup_includes_stock():
    products, stock = InMemoryProductStore(), InMemoryStockStore()
    barcodes = InMemoryBarcodeStore(products)
    service = product_service(products, stock, barcodes)
    service.create(Product(sku="COLA", name="Cola", quantity=12))
    barcodes.add(barcodes.product_id("COLA"), Barcode(value="5000112637922"))

    scanned = service.lookup("5000112637922")

    assert (scanned.product.sku, scanned.product.quantity) == ("COLA", 12)
    with pytest.raises(UnknownBarcodeError):
        service.lookup("nope")


def test_each_stock_change_is_recorded_as_one_movement_of_its_kind():
    stock = InMemoryStockStore()
    service = product_service(InMemoryProductStore(), stock)
    service.create(Product(sku="COLA", name="Cola", quantity=12))

    service.adjust_stock("COLA", 24, "receipt")
    service.adjust_stock("COLA", -1, "sale")
    service.adjust_stock("COLA", -2)

    assert stock.changes == [
        ("COLA", "adjustment", 12), ("COLA", "receipt", 24),
        ("COLA", "sale", -1), ("COLA", "adjustment", -2),
    ]
    assert service.get("COLA").quantity == 33


def test_refused_or_empty_stock_change_records_no_movement():
    stock = InMemoryStockStore()
    service = product_service(InMemoryProductStore(), stock)
    service.create(Product(sku="COLA", name="Cola", quantity=1))

    with pytest.raises(InsufficientStockError):
        service.adjust_stock("COLA", -2, "sale")
    service.adjust_stock("COLA", 0)

    assert stock.changes == [("COLA", "adjustment", 1)]


def test_history_is_newest_first_and_paginated():
    service = product_service(InMemoryProductStore(), InMemoryStockStore())
    service.create(Product(sku="COLA", name="Cola", quantity=5))
    service.adjust_stock("COLA", 24, "receipt")
    service.adjust_stock("COLA", -2, note="Dropped crate")

    history = service.history("COLA")
    assert [(m.kind, m.quantity_change, m.note) for m in history] == [
        ("adjustment", -2, "Dropped crate"), ("receipt", 24, None), ("adjustment", 5, None),
    ]
    assert service.history("COLA", limit=1, offset=1) == history[1:2]


def test_history_of_unknown_product_is_not_found(service):
    with pytest.raises(ProductNotFoundError):
        service.history("NOPE")


@pytest.mark.parametrize(("gross", "rate", "vat"), [
    (120, "standard", 20), (90, "standard", 15), (1, "standard", 0), (3, "standard", 1),
    (50, "reduced", 2), (105, "reduced", 5), (100, "zero", 0), (100, "exempt", 0),
])
def test_vat_is_included_in_the_price_and_rounded_to_the_penny(gross, rate, vat):
    from app.modules.stock.models import vat_in

    assert vat_in(gross, VatRate(rate)) == vat
