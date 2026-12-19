"""Catalogue data models and errors, shared by the catalogue service and repository."""

from decimal import Decimal
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class VatRate(StrEnum):
    """VAT rate applied to a product; prices always include VAT."""

    STANDARD = "standard"
    REDUCED = "reduced"
    ZERO = "zero"
    EXEMPT = "exempt"


class Product(BaseModel):
    """Immutable product snapshot. The catalogue owns everything but `quantity`, which the
    stock module fills in from its own database. It can be below zero after a till sale of an
    item the record said was out of stock."""

    model_config = ConfigDict(frozen=True)

    sku: str = Field(min_length=1)
    name: str = Field(min_length=1)
    quantity: int = Field(default=0, strict=True)
    price_pence: int | None = Field(default=None, strict=True, ge=0)
    vat_rate: VatRate = VatRate.STANDARD
    archived: bool = Field(default=False, strict=True)


class NewProduct(Product):
    """Request to create a product, which must have a price and can't start below zero."""

    quantity: int = Field(default=0, strict=True, ge=0)
    price_pence: int = Field(strict=True, ge=0)


class ProductChanges(BaseModel):
    """Partial edit of a product; omitted or null fields stay unchanged."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str | None = Field(default=None, min_length=1)
    price_pence: int | None = Field(default=None, strict=True, ge=0)
    vat_rate: VatRate | None = None
    archived: bool | None = Field(default=None, strict=True)


class BarcodeKind(StrEnum):
    GTIN = "gtin"  # printed manufacturer barcode (EAN/UPC)
    INTERNAL = "internal"  # shop's own label
    SUPPLIER = "supplier"  # supplier or case code


class Barcode(BaseModel):
    """A barcode on a product. A case barcode has `units_per_scan` above 1."""

    model_config = ConfigDict(frozen=True)

    value: str = Field(min_length=1, max_length=64, pattern=r"^\S+$")
    kind: BarcodeKind = BarcodeKind.GTIN
    units_per_scan: int = Field(default=1, strict=True, gt=0)


class ScannedProduct(BaseModel):
    """Result of a scanner lookup: the product and how many units one scan counts as."""

    model_config = ConfigDict(frozen=True)

    barcode: str
    units_per_scan: int
    product: Product


class UnknownProductError(KeyError):
    """No visible product has this SKU."""


class DuplicateSKUError(Exception):
    """A product already exists with this SKU."""


class BarcodeInUseError(Exception):
    """The barcode is already on a product in this shop."""

    def __init__(self, value: str, product_name: str) -> None:
        super().__init__(f"Barcode {value} is already on {product_name}")
        self.product_name = product_name


class UnknownBarcodeError(KeyError):
    """No visible product has this barcode."""


class RejectedRow(BaseModel):
    """A CSV row that was not imported. `line` counts the header as line 1."""

    line: int
    reason: str


class ProductImport(BaseModel):
    """Progress and outcome of a CSV product import."""

    id: UUID | None = None  # set once saved
    created: int = 0
    updated: int = 0
    unchanged: int = 0
    rejected: list[RejectedRow] = Field(default_factory=list)


class ImportRow(BaseModel):
    """One CSV row, blank cells left out. `price` is in pounds with VAT, e.g. 1.25 or £1.25."""

    model_config = ConfigDict(frozen=True, str_strip_whitespace=True)

    sku: str = Field(min_length=1)
    name: str = Field(min_length=1)
    price: Decimal = Field(ge=0, decimal_places=2)
    vat_rate: VatRate = VatRate.STANDARD
    barcode: str | None = Field(default=None, max_length=64, pattern=r"^\S+$")

    @field_validator("price", mode="before")
    @classmethod
    def _drop_pound_sign(cls, value: object) -> object:
        return value.strip().removeprefix("£") if isinstance(value, str) else value

    def product(self) -> NewProduct:
        return NewProduct(
            sku=self.sku, name=self.name, price_pence=int(self.price * 100), vat_rate=self.vat_rate,
        )


class UnknownImportError(KeyError):
    """No import in this shop has this ID."""


class ShopRequiredError(PermissionError):
    """No shop is visible to this request."""


class InvalidImportError(ValueError):
    """The upload cannot be imported at all, e.g. a required column is missing."""


class UpsertResult(StrEnum):
    CREATED = "created"
    UPDATED = "updated"
    UNCHANGED = "unchanged"
