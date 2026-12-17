"""Product and stock business rules. Other features must request balance changes here."""

from typing import Protocol
from uuid import UUID

from pydantic import BaseModel, Field

from app.modules.catalogue.service import NewProduct, Product, ProductChanges


class DuplicateSKUError(Exception):
    """A product already exists with this SKU."""


class InsufficientStockError(Exception):
    """A stock adjustment would make the quantity negative."""


class ShopRequiredError(Exception):
    """No shop is visible to this request."""


class ProductNotFoundError(KeyError):
    """No visible product has this SKU."""


class StockAdjustment(BaseModel):
    delta: int = Field(strict=True)


class ProductStore(Protocol):
    """Product storage. Methods return None where the row doesn't exist or wasn't written."""

    def current_shop(self) -> UUID | None: ...

    def create(self, shop: UUID, product: Product) -> Product | None: ...

    def list_all(
        self, *, sku: str | None, archived: bool | None, limit: int, offset: int,
        search: str | None = None,
    ) -> list[Product]:
        """`search` keeps products whose SKU or name contains it, ignoring case."""
        ...

    def get(self, sku: str) -> Product | None: ...

    def update(self, sku: str, changes: ProductChanges) -> Product | None: ...

    def adjust_stock(self, sku: str, delta: int) -> Product | None:
        """Apply the delta only if the quantity stays at zero or above."""
        ...

    def has_history(self, sku: str) -> bool | None:
        """Lock the product until commit and say whether stock or sales records use it."""
        ...

    def delete(self, sku: str) -> None:
        """Delete the product with its barcodes and quick keys."""
        ...


class ProductService:
    def __init__(self, store: ProductStore) -> None:
        self._store = store

    def create(self, product: NewProduct | Product) -> Product:
        shop = self._store.current_shop()
        if shop is None:
            raise ShopRequiredError
        created = self._store.create(shop, product)
        if created is None:
            raise DuplicateSKUError(product.sku)
        return created

    def list_all(
        self, *, sku: str | None = None, archived: bool | None = None,
        limit: int = 50, offset: int = 0, search: str | None = None,
    ) -> list[Product]:
        return self._store.list_all(
            sku=sku, archived=archived, limit=limit, offset=offset, search=search or None,
        )

    def get(self, sku: str) -> Product:
        product = self._store.get(sku)
        if product is None:
            raise ProductNotFoundError(sku)
        return product

    def update(self, sku: str, changes: ProductChanges) -> Product:
        product = self._store.update(sku, changes)
        if product is None:
            raise ProductNotFoundError(sku)
        return product

    def adjust_stock(self, sku: str, delta: int) -> Product:
        """Stock can't go below zero; the store applies the change atomically."""
        product = self._store.adjust_stock(sku, delta)
        if product is not None:
            return product
        self.get(sku)  # ProductNotFoundError when the SKU isn't visible
        raise InsufficientStockError(sku)

    def retire(self, sku: str) -> Product | None:
        """Archive a product that has stock or sales history, otherwise delete it.

        Returns the archived product, or None when it was deleted.
        """
        history = self._store.has_history(sku)
        if history is None:
            raise ProductNotFoundError(sku)
        if history:
            return self.update(sku, ProductChanges(archived=True))
        self._store.delete(sku)
        return None
