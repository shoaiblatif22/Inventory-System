"""Validation of back office form posts. Turns form fields into the services' request models."""

from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from app.modules.catalogue.service import Barcode, ProductChanges, VatRate


class ProductForm(BaseModel):
    """The product edit form. `price` is in pounds with VAT, e.g. 0.90 or £0.90."""

    model_config = ConfigDict(frozen=True, str_strip_whitespace=True)

    name: str = Field(min_length=1)
    price: Decimal = Field(ge=0, decimal_places=2)
    vat_rate: VatRate

    @field_validator("price", mode="before")
    @classmethod
    def _drop_pound_sign(cls, value: object) -> object:
        return value.strip().removeprefix("£") if isinstance(value, str) else value

    def changes(self) -> ProductChanges:
        return ProductChanges(
            name=self.name, price_pence=int(self.price * 100), vat_rate=self.vat_rate,
        )


class StockForm(BaseModel):
    """Units received. The back office only adds stock; corrections come with stock takes."""

    quantity: int = Field(gt=0, le=100_000)


class BarcodeForm(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    value: str

    def barcode(self) -> Barcode:
        return Barcode(value=self.value)


def field_errors(error: ValidationError) -> dict[str, str]:
    """One plain-English message per field, for showing next to the form input."""
    messages = {
        "name": "Enter a name.",
        "price": "Enter a price in pounds, like 0.90.",
        "vat_rate": "Choose a VAT rate.",
        "quantity": "Enter a whole number of units above 0.",
        "value": "Enter a barcode with no spaces, up to 64 characters.",
    }
    errors: dict[str, str] = {}
    for detail in error.errors():
        field = str(detail["loc"][0]) if detail["loc"] else ""
        errors.setdefault(field, messages.get(field, str(detail["msg"])))
    return errors
