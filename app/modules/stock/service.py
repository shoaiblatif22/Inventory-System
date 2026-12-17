"""Product and stock business rules. Product details come from the catalogue module, and
quantities from the stock database. Other features must request balance changes here."""

from typing import Protocol

from pydantic import BaseModel, Field

from app.modules.catalogue.service import (
    BarcodeService,
    DuplicateSKUError,
    NewProduct,
    Product,
    ProductCatalogue,
    ProductChanges,
    ScannedProduct,
    ShopRequiredError,
    UnknownBarcodeError,
)
from app.modules.catalogue.service import UnknownProductError as ProductNotFoundError

__all__ = [
    "DuplicateSKUError",
    "InsufficientStockError",
    "ProductNotFoundError",
    "ProductService",
    "ShopRequiredError",
    "StockAdjustment",
    "StockStore",
    "UnknownBarcodeError",
]


class InsufficientStockError(Exception):
    """A stock adjustment would make the quantity negative."""


class StockAdjustment(BaseModel):
    delta: int = Field(strict=True)


class StockStore(Protocol):
    """Stock levels for the current shop. A product with no level holds zero units."""

    def quantities(self, skus: list[str]) -> dict[str, int]: ...

    def adjust(self, sku: str, delta: int) -> int | None:
        """Apply the delta only if the quantity stays at zero or above. Returns the new
        quantity, or None if it would go negative."""
        ...

    def has_record(self, sku: str) -> bool:
        """Whether the product has ever been stocked."""
        ...


class ProductService:
    """Products with their stock. Writes go to one database at a time: catalogue first."""

    def __init__(
        self, catalogue: ProductCatalogue, barcodes: BarcodeService, stock: StockStore,
    ) -> None:
        self._catalogue = catalogue
        self._barcodes = barcodes
        self._stock = stock

    def _with_stock(self, products: list[Product]) -> list[Product]:
        quantities = self._stock.quantities([product.sku for product in products])
        return [product.model_copy(update={"quantity": quantities.get(product.sku, 0)})
                for product in products]

    def create(self, product: NewProduct | Product) -> Product:
        created = self._catalogue.create(product)
        if product.quantity:
            self._stock.adjust(product.sku, product.quantity)
        return created.model_copy(update={"quantity": product.quantity})

    def list_all(
        self, *, sku: str | None = None, archived: bool | None = None,
        limit: int = 50, offset: int = 0, search: str | None = None,
    ) -> list[Product]:
        return self._with_stock(self._catalogue.list_all(
            sku=sku, archived=archived, limit=limit, offset=offset, search=search,
        ))

    def get(self, sku: str) -> Product:
        return self._with_stock([self._catalogue.get(sku)])[0]

    def update(self, sku: str, changes: ProductChanges) -> Product:
        return self._with_stock([self._catalogue.update(sku, changes)])[0]

    def lookup(self, barcode: str) -> ScannedProduct:
        """Scanner lookup: the product, its stock and how many units one scan counts as."""
        scanned = self._barcodes.lookup(barcode)
        return scanned.model_copy(update={"product": self._with_stock([scanned.product])[0]})

    def adjust_stock(self, sku: str, delta: int) -> Product:
        """Stock can't go below zero; the store applies the change atomically."""
        product = self._catalogue.get(sku)
        quantity = self._stock.adjust(sku, delta)
        if quantity is None:
            raise InsufficientStockError(sku)
        return product.model_copy(update={"quantity": quantity})

    def retire(self, sku: str) -> Product | None:
        """Archive a product that has ever been stocked, otherwise delete it.

        Returns the archived product, or None when it was deleted.
        """
        if self._stock.has_record(sku):
            return self.update(sku, ProductChanges(archived=True))
        self._catalogue.delete(sku)
        return None
