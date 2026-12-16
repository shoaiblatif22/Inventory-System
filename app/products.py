"""Product models and in-memory inventory storage."""

from threading import Lock

from pydantic import BaseModel, ConfigDict, Field


class Product(BaseModel):
    model_config = ConfigDict(frozen=True)

    sku: str = Field(min_length=1)
    name: str = Field(min_length=1)
    quantity: int = Field(default=0, strict=True, ge=0)


class StockAdjustment(BaseModel):
    delta: int = Field(strict=True)


class DuplicateSKUError(Exception):
    """A product already exists with this SKU."""


class InsufficientStockError(Exception):
    """A stock adjustment would make the quantity negative."""


class ProductRepository:
    def __init__(self) -> None:
        self._products: dict[str, Product] = {}
        self._lock = Lock()

    def create(self, product: Product) -> Product:
        with self._lock:
            if product.sku in self._products:
                raise DuplicateSKUError(product.sku)
            self._products[product.sku] = product
        return product

    def list_all(self) -> list[Product]:
        with self._lock:
            return [self._products[sku] for sku in sorted(self._products)]

    def get(self, sku: str) -> Product:
        with self._lock:
            return self._products[sku]

    def adjust_stock(self, sku: str, delta: int) -> Product:
        with self._lock:
            product = self._products[sku]
            quantity = product.quantity + delta
            if quantity < 0:
                raise InsufficientStockError(sku)
            updated = Product(sku=product.sku, name=product.name, quantity=quantity)
            self._products[sku] = updated
            return updated
