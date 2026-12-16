"""Catalogue data models and errors, shared by the catalogue service and repository."""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class VatRate(StrEnum):
    """VAT rate applied to a product; prices always include VAT."""

    STANDARD = "standard"
    REDUCED = "reduced"
    ZERO = "zero"
    EXEMPT = "exempt"


class Product(BaseModel):
    """Immutable product snapshot; stock owns the persisted quantity."""

    model_config = ConfigDict(frozen=True)

    sku: str = Field(min_length=1)
    name: str = Field(min_length=1)
    quantity: int = Field(default=0, strict=True, ge=0)
    price_pence: int | None = Field(default=None, strict=True, ge=0)
    vat_rate: VatRate = VatRate.STANDARD
    archived: bool = Field(default=False, strict=True)


class NewProduct(Product):
    """Request to create a product, which must have a price."""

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


class BarcodeInUseError(Exception):
    """The barcode is already on a product in this shop."""

    def __init__(self, value: str, product_name: str) -> None:
        super().__init__(f"Barcode {value} is already on {product_name}")
        self.product_name = product_name


class UnknownBarcodeError(KeyError):
    """No visible product has this barcode."""
