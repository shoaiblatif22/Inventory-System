"""Stock abstractions. Controllers depend on ProductServiceInterface and the service depends on
StockStore; service.py and repository.py implement them, and app.__main__ wires the concrete
classes together (Dependency Inversion Principle)."""

from abc import ABC, abstractmethod

from app.modules.catalogue.service import (
    NewProduct,
    Product,
    ProductChanges,
    ScannedProduct,
)
from app.modules.stock.models import MovementKind, StockMovement


class StockStore(ABC):
    """Stock levels for the current shop. A product with no level holds zero units."""

    @abstractmethod
    def quantities(self, skus: list[str]) -> dict[str, int]: ...

    @abstractmethod
    def adjust(
        self, sku: str, delta: int, kind: MovementKind, note: str | None = None,
    ) -> int | None:
        """Apply the delta only if the quantity stays at zero or above, and record it as one
        movement of this kind, with the note, in the same transaction. Returns the new quantity, or None if
        it would go negative (then nothing is written)."""

    @abstractmethod
    def movements(self, sku: str, *, limit: int, offset: int) -> list[StockMovement]:
        """The product's movements, newest first."""

    @abstractmethod
    def has_record(self, sku: str) -> bool:
        """Whether the product has ever been stocked."""


class ProductServiceInterface(ABC):
    """Products with their stock. This is the only writer of stock: other features change
    stock by calling adjust_stock, never by writing the stock database."""

    @abstractmethod
    def create(self, product: NewProduct | Product) -> Product:
        """Raises ShopRequiredError without a shop, DuplicateSKUError if the SKU exists."""

    @abstractmethod
    def list_all(
        self, *, sku: str | None = None, archived: bool | None = None,
        limit: int = 50, offset: int = 0, search: str | None = None,
    ) -> list[Product]: ...

    @abstractmethod
    def get(self, sku: str) -> Product:
        """Raises ProductNotFoundError if the SKU doesn't exist."""

    @abstractmethod
    def update(self, sku: str, changes: ProductChanges) -> Product:
        """Raises ProductNotFoundError if the SKU doesn't exist."""

    @abstractmethod
    def lookup(self, barcode: str) -> ScannedProduct:
        """Scanner lookup: the product, its stock and how many units one scan counts as.

        Raises UnknownBarcodeError if no product in the shop has this barcode.
        """

    @abstractmethod
    def adjust_stock(
        self, sku: str, delta: int, kind: MovementKind = "adjustment", note: str | None = None,
    ) -> Product:
        """Change stock and record why. Stock can't go below zero: raises
        InsufficientStockError instead. Raises ProductNotFoundError for an unknown SKU."""

    @abstractmethod
    def history(self, sku: str, *, limit: int = 50, offset: int = 0) -> list[StockMovement]:
        """The product's stock movements, newest first. Raises ProductNotFoundError if the SKU
        doesn't exist in this shop."""

    @abstractmethod
    def retire(self, sku: str) -> Product | None:
        """Archive a product that has ever been stocked, otherwise delete it.

        Returns the archived product, or None when it was deleted.
        """
