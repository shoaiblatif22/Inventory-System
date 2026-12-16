import pytest
from pydantic import ValidationError

from app.modules.catalogue.service import Product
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
