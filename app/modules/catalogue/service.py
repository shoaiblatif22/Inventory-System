"""Catalogue public API: models and barcode rules. Other features import from here."""

from typing import Protocol
from uuid import UUID

from app.modules.catalogue.models import (
    Barcode,
    BarcodeInUseError,
    BarcodeKind,
    NewProduct,
    Product,
    ProductChanges,
    ScannedProduct,
    UnknownBarcodeError,
    UnknownProductError,
    VatRate,
)

__all__ = [
    "Barcode",
    "BarcodeInUseError",
    "BarcodeKind",
    "BarcodeService",
    "BarcodeStore",
    "NewProduct",
    "Product",
    "ProductChanges",
    "ScannedProduct",
    "UnknownBarcodeError",
    "UnknownProductError",
    "VatRate",
]


class BarcodeStore(Protocol):
    """Barcode storage for the current shop."""

    def product_id(self, sku: str) -> UUID | None: ...

    def add(self, product_id: UUID, barcode: Barcode) -> bool:
        """False if the shop already uses this barcode."""
        ...

    def owner_name(self, value: str) -> str | None: ...

    def list_for(self, product_id: UUID) -> list[Barcode]: ...

    def remove(self, product_id: UUID, value: str) -> bool: ...

    def lookup(self, value: str) -> ScannedProduct | None: ...


class BarcodeService:
    def __init__(self, store: BarcodeStore) -> None:
        self._store = store

    def _product_id(self, sku: str) -> UUID:
        product_id = self._store.product_id(sku)
        if product_id is None:
            raise UnknownProductError(sku)
        return product_id

    def add(self, sku: str, barcode: Barcode) -> Barcode:
        """Barcodes are unique within a shop; other shops may use the same one."""
        if not self._store.add(self._product_id(sku), barcode):
            raise BarcodeInUseError(barcode.value, self._store.owner_name(barcode.value) or "")
        return barcode

    def list_for(self, sku: str) -> list[Barcode]:
        return self._store.list_for(self._product_id(sku))

    def remove(self, sku: str, value: str) -> None:
        if not self._store.remove(self._product_id(sku), value):
            raise UnknownBarcodeError(value)

    def lookup(self, value: str) -> ScannedProduct:
        found = self._store.lookup(value)
        if found is None:
            raise UnknownBarcodeError(value)
        return found
