import pytest
from pydantic import ValidationError

from app.modules.catalogue.service import NewProduct, Product, ProductChanges, VatRate
from app.modules.stock.service import (
    DuplicateSKUError,
    InsufficientStockError,
    ProductRepository,
)


@pytest.fixture
def repository():
    return ProductRepository()


def test_create_and_get_product_with_default_quantity(repository):
    product = Product(sku="ABC-1", name="Widget")

    assert repository.create(product) == product
    assert repository.get("ABC-1") == product
    assert product.quantity == 0


def test_product_snapshot_cannot_write_quantity_outside_stock_service(repository):
    snapshot = repository.create(Product(sku="ABC-1", name="Widget", quantity=5))

    with pytest.raises(ValidationError, match="Instance is frozen"):
        snapshot.quantity = 8

    assert repository.get("ABC-1").quantity == 5


def test_duplicate_sku_does_not_replace_product(repository):
    original = repository.create(Product(sku="ABC-1", name="Widget", quantity=5))

    with pytest.raises(DuplicateSKUError):
        repository.create(Product(sku="ABC-1", name="Replacement"))

    assert repository.get("ABC-1") == original


def test_list_all_is_sorted_by_sku(repository):
    assert repository.list_all() == []
    last = repository.create(Product(sku="XYZ", name="Widget"))
    first = repository.create(Product(sku="ABC-1", name="Widget"))

    assert repository.list_all() == [first, last]


def test_unknown_sku_cannot_be_read_or_adjusted(repository):
    with pytest.raises(KeyError):
        repository.get("XYZ")
    with pytest.raises(KeyError):
        repository.adjust_stock("XYZ", 1)

    assert repository.list_all() == []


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


def test_update_changes_only_given_fields(repository):
    repository.create(Product(sku="ABC-1", name="Widget", quantity=5, price_pence=100))

    updated = repository.update("ABC-1", ProductChanges(price_pence=200, vat_rate=VatRate.ZERO))

    assert updated == Product(
        sku="ABC-1", name="Widget", quantity=5, price_pence=200, vat_rate=VatRate.ZERO,
    )
    assert repository.get("ABC-1") == updated


def test_update_unknown_sku_raises_key_error(repository):
    with pytest.raises(KeyError):
        repository.update("XYZ", ProductChanges(price_pence=1))


def test_product_changes_rejects_unknown_fields():
    with pytest.raises(ValidationError):
        ProductChanges(quantity=3)


def test_list_all_paginates_after_sorting(repository):
    for sku in ("C", "A", "B"):
        repository.create(Product(sku=sku, name="Widget"))

    page = repository.list_all(limit=1, offset=1)

    assert [product.sku for product in page] == ["B"]


def test_list_all_filters_by_sku_and_archived_status(repository):
    repository.create(Product(sku="A", name="Widget"))
    repository.create(Product(sku="B", name="Widget", archived=True))

    assert [p.sku for p in repository.list_all(sku="A")] == ["A"]
    assert [p.sku for p in repository.list_all(archived=True)] == ["B"]
    assert [p.sku for p in repository.list_all(archived=False)] == ["A"]


def test_create_rejects_negative_quantity():
    with pytest.raises(ValidationError):
        Product(sku="ABC-1", name="Widget", quantity=-1)


@pytest.mark.parametrize(("delta", "quantity"), [(2, 7), (-2, 3), (-5, 0), (0, 5)])
def test_adjust_stock_returns_and_stores_updated_product(repository, delta, quantity):
    repository.create(Product(sku="ABC-1", name="Widget", quantity=5))

    updated = repository.adjust_stock("ABC-1", delta)

    assert updated == Product(sku="ABC-1", name="Widget", quantity=quantity)
    assert repository.get("ABC-1") == updated


def test_adjust_stock_rejects_negative_result_without_mutating_product(repository):
    original = repository.create(Product(sku="ABC-1", name="Widget", quantity=3))

    with pytest.raises(InsufficientStockError):
        repository.adjust_stock("ABC-1", -4)

    assert repository.get("ABC-1") == original
