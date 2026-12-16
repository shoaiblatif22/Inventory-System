"""Catalogue public API: models, barcode rules and CSV imports. Other features import from here."""

import csv
import io
from typing import Protocol
from uuid import UUID

from pydantic import ValidationError

from app.modules.catalogue.models import (
    Barcode,
    BarcodeInUseError,
    BarcodeKind,
    ImportRow,
    ImportStatus,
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
    "ImportService",
    "ImportStatus",
    "ImportStore",
    "InvalidImportError",
    "NewProduct",
    "Product",
    "ProductChanges",
    "ProductImport",
    "RejectedRow",
    "ScannedProduct",
    "ShopRequiredError",
    "UnknownBarcodeError",
    "UnknownImportError",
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


REQUIRED_COLUMNS = {"sku", "name", "price"}
COLUMNS = REQUIRED_COLUMNS | {"vat_rate", "barcode"}


class ImportStore(Protocol):
    """CSV import storage for the current shop."""

    def start(self, source: str) -> ProductImport | None:
        """Save a pending import and queue its job. None when no shop is visible."""
        ...

    def get(self, import_id: UUID) -> ProductImport | None: ...

    def pending_source(self, import_id: UUID) -> str | None:
        """The file of a pending import, locked until commit. None if absent or finished."""
        ...

    def barcode_owner(self, barcode: str) -> str | None:
        """SKU of the product that has this barcode, if any."""
        ...

    def upsert(self, product: NewProduct) -> UpsertResult:
        """Create the product, or update name, price and VAT rate of the existing SKU."""
        ...

    def add_barcode(self, sku: str, barcode: str) -> None:
        """Give the product this barcode unless it already has it."""
        ...

    def finish(self, result: ProductImport) -> None: ...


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

    def start(self, source: str) -> ProductImport:
        """Check the header and queue the import. Rows are checked when the worker runs it."""
        missing = REQUIRED_COLUMNS - set(_header(source))
        if missing:
            raise InvalidImportError(f"Missing columns: {', '.join(sorted(missing))}")
        started = self._store.start(source)
        if started is None:
            raise ShopRequiredError
        return started

    def get(self, import_id: UUID) -> ProductImport:
        found = self._store.get(import_id)
        if found is None:
            raise UnknownImportError(import_id)
        return found

    def run(self, import_id: UUID) -> ProductImport | None:
        """Import every valid row; reject the rest with a reason. None if already finished."""
        source = self._store.pending_source(import_id)
        if source is None:
            return None
        result = ProductImport(id=import_id, status=ImportStatus.DONE)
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
        self._store.finish(finished)
        return finished

    def fail(self, import_id: UUID, error: str) -> None:
        self._store.finish(ProductImport(id=import_id, status=ImportStatus.FAILED, error=error))
