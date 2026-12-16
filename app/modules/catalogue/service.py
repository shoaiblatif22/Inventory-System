"""Public catalogue product representation."""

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
