"""Catalogue public API: products, barcode rules and CSV imports. Other features import from here."""

import csv
import io
from typing import Protocol
from uuid import UUID

from pydantic import ValidationError

from app.modules.catalogue.models import (
    Barcode,
    BarcodeInUseError,
    BarcodeKind,
    DuplicateSKUError,
    ImportRow,
    InvalidImportError,
    NewProduct,
    Product,
    ProductChanges,
    ProductImport,
    RejectedRow,
    ScannedProduct,
    ShopRequiredError,
    UnknownBarcodeError,
    UnknownImportError,
    UnknownProductError,
    UpsertResult,
    VatRate,
)

__all__ = [
    "Barcode",
    "BarcodeInUseError",
    "BarcodeKind",
    "BarcodeService",
    "BarcodeStore",
    "DuplicateSKUError",
    "ImportService",
    "ImportStore",
    "InvalidImportError",
    "NewProduct",
    "Product",
    "ProductCatalogue",
    "ProductChanges",
    "ProductImport",
    "ProductStore",
    "RejectedRow",
    "ScannedProduct",
    "ShopRequiredError",
    "UnknownBarcodeError",
    "UnknownImportError",
    "UnknownProductError",
    "VatRate",
]


class ProductStore(Protocol):
    """Product storage for the current shop. None where the row doesn't exist or wasn't written."""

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

    def delete(self, sku: str) -> bool:
        """Delete the product with its barcodes. False if it doesn't exist."""
        ...


class ProductCatalogue:
    """Product details: name, price, VAT rate and archived state. Quantities belong to stock."""

    def __init__(self, store: ProductStore) -> None:
        self._store = store

    def create(self, product: Product) -> Product:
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
            raise UnknownProductError(sku)
        return product

    def update(self, sku: str, changes: ProductChanges) -> Product:
        product = self._store.update(sku, changes)
        if product is None:
            raise UnknownProductError(sku)
        return product

    def delete(self, sku: str) -> None:
        if not self._store.delete(sku):
            raise UnknownProductError(sku)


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


REQUIRED_COLUMNS = {"sku", "name", "price"}
COLUMNS = REQUIRED_COLUMNS | {"vat_rate", "barcode"}


class ImportStore(Protocol):
    """CSV import storage for the current shop."""

    def current_shop(self) -> UUID | None: ...

    def save(self, result: ProductImport) -> ProductImport:
        """Record a finished import and return it with its ID."""
        ...

    def get(self, import_id: UUID) -> ProductImport | None: ...

    def barcode_owner(self, barcode: str) -> str | None:
        """SKU of the product that has this barcode, if any."""
        ...

    def upsert(self, product: NewProduct) -> UpsertResult:
        """Create the product, or update name, price and VAT rate of the existing SKU."""
        ...

    def add_barcode(self, sku: str, barcode: str) -> None:
        """Give the product this barcode unless it already has it."""
        ...


def _header(source: str) -> list[str]:
    return [_column(name) for name in next(csv.reader(io.StringIO(source)), [])]


def _column(name: str) -> str:
    return name.strip().lower().replace(" ", "_")


def _reason(error: ValidationError) -> str:
    return "; ".join(
        f"{'.'.join(str(part) for part in detail['loc'])}: {detail['msg']}"
        for detail in error.errors()
    )


class ImportService:
    def __init__(self, store: ImportStore) -> None:
        self._store = store

    def run(self, source: str) -> ProductImport:
        """Import every valid row and reject the rest with a reason, in this request."""
        missing = REQUIRED_COLUMNS - set(_header(source))
        if missing:
            raise InvalidImportError(f"Missing columns: {', '.join(sorted(missing))}")
        if self._store.current_shop() is None:
            raise ShopRequiredError
        result = ProductImport()
        counts = dict.fromkeys(UpsertResult, 0)
        seen: set[str] = set()
        reader = csv.reader(io.StringIO(source))
        header = [_column(name) for name in next(reader, [])]
        for values in reader:
            line = reader.line_num
            cells = {key: value.strip() for key, value in zip(header, values, strict=False)
                     if key in COLUMNS and value.strip()}
            if not cells:
                continue
            try:
                parsed = ImportRow.model_validate(cells)
            except ValidationError as error:
                result.rejected.append(RejectedRow(line=line, reason=_reason(error)))
                continue
            if parsed.sku in seen:
                result.rejected.append(RejectedRow(line=line, reason="SKU repeated in this file"))
                continue
            owner = parsed.barcode and self._store.barcode_owner(parsed.barcode)
            if owner and owner != parsed.sku:
                result.rejected.append(RejectedRow(
                    line=line, reason=f"Barcode {parsed.barcode} is already on {owner}",
                ))
                continue
            seen.add(parsed.sku)
            counts[self._store.upsert(parsed.product())] += 1
            if parsed.barcode and not owner:
                self._store.add_barcode(parsed.sku, parsed.barcode)
        finished = result.model_copy(update={
            "created": counts[UpsertResult.CREATED],
            "updated": counts[UpsertResult.UPDATED],
            "unchanged": counts[UpsertResult.UNCHANGED],
        })
        return self._store.save(finished)

    def get(self, import_id: UUID) -> ProductImport:
        found = self._store.get(import_id)
        if found is None:
            raise UnknownImportError(import_id)
        return found

