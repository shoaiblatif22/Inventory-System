"""Catalogue abstractions. Controllers depend on the service interfaces and services depend on
the store interfaces; the concrete classes in service.py and repository.py implement them, and
app.__main__ wires the concrete classes together (Dependency Inversion Principle)."""

from abc import ABC, abstractmethod
from uuid import UUID

from app.modules.catalogue.models import (
    Barcode,
    NewProduct,
    Product,
    ProductChanges,
    ProductImport,
    ScannedProduct,
    UpsertResult,
)


class ProductStore(ABC):
    """Product storage for the current shop. None where the row doesn't exist or wasn't written."""

    @abstractmethod
    def current_shop(self) -> UUID | None: ...

    @abstractmethod
    def create(self, shop: UUID, product: Product) -> Product | None: ...

    @abstractmethod
    def list_all(
        self, *, sku: str | None, archived: bool | None, limit: int, offset: int,
        search: str | None = None,
    ) -> list[Product]:
        """`search` keeps products whose SKU or name contains it, ignoring case."""

    @abstractmethod
    def get(self, sku: str) -> Product | None: ...

    @abstractmethod
    def update(self, sku: str, changes: ProductChanges) -> Product | None: ...

    @abstractmethod
    def delete(self, sku: str) -> bool:
        """Delete the product with its barcodes. False if it doesn't exist."""


class BarcodeStore(ABC):
    """Barcode storage for the current shop."""

    @abstractmethod
    def product_id(self, sku: str) -> UUID | None: ...

    @abstractmethod
    def add(self, product_id: UUID, barcode: Barcode) -> bool:
        """False if the shop already uses this barcode."""

    @abstractmethod
    def owner_name(self, value: str) -> str | None: ...

    @abstractmethod
    def list_for(self, product_id: UUID) -> list[Barcode]: ...

    @abstractmethod
    def remove(self, product_id: UUID, value: str) -> bool: ...

    @abstractmethod
    def lookup(self, value: str) -> ScannedProduct | None: ...


class ImportStore(ABC):
    """CSV import storage for the current shop."""

    @abstractmethod
    def current_shop(self) -> UUID | None: ...

    @abstractmethod
    def save(self, result: ProductImport) -> ProductImport:
        """Record a finished import and return it with its ID."""

    @abstractmethod
    def get(self, import_id: UUID) -> ProductImport | None: ...

    @abstractmethod
    def barcode_owner(self, barcode: str) -> str | None:
        """SKU of the product that has this barcode, if any."""

    @abstractmethod
    def upsert(self, product: NewProduct) -> UpsertResult:
        """Create the product, or update name, price and VAT rate of the existing SKU."""

    @abstractmethod
    def add_barcode(self, sku: str, barcode: str) -> None:
        """Give the product this barcode unless it already has it."""


class ProductCatalogueInterface(ABC):
    """Product details: name, price, VAT rate and archived state. Quantities belong to stock."""

    @abstractmethod
    def create(self, product: Product) -> Product:
        """Raises ShopRequiredError without a shop, DuplicateSKUError if the SKU exists."""

    @abstractmethod
    def list_all(
        self, *, sku: str | None = None, archived: bool | None = None,
        limit: int = 50, offset: int = 0, search: str | None = None,
    ) -> list[Product]: ...

    @abstractmethod
    def get(self, sku: str) -> Product:
        """Raises UnknownProductError if the SKU doesn't exist."""

    @abstractmethod
    def update(self, sku: str, changes: ProductChanges) -> Product:
        """Raises UnknownProductError if the SKU doesn't exist."""

    @abstractmethod
    def delete(self, sku: str) -> None:
        """Raises UnknownProductError if the SKU doesn't exist."""


class BarcodeServiceInterface(ABC):
    """Barcode rules: a barcode is unique within a shop; other shops may use the same one."""

    @abstractmethod
    def add(self, sku: str, barcode: Barcode) -> Barcode:
        """Raises UnknownProductError, or BarcodeInUseError if the shop already uses it."""

    @abstractmethod
    def list_for(self, sku: str) -> list[Barcode]:
        """Raises UnknownProductError if the SKU doesn't exist."""

    @abstractmethod
    def remove(self, sku: str, value: str) -> None:
        """Raises UnknownProductError or UnknownBarcodeError."""

    @abstractmethod
    def lookup(self, value: str) -> ScannedProduct:
        """Raises UnknownBarcodeError if no product in the shop has this barcode."""


class ImportServiceInterface(ABC):
    """CSV product imports."""

    @abstractmethod
    def run(self, source: str) -> ProductImport:
        """Import every valid row and reject the rest with a reason, in this request.

        Raises InvalidImportError for missing columns, ShopRequiredError without a shop.
        """

    @abstractmethod
    def get(self, import_id: UUID) -> ProductImport:
        """Raises UnknownImportError if the import doesn't exist."""
