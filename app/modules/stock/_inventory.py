"""Stock-owned in-memory inventory storage."""

from threading import Lock

from app.modules.catalogue.service import Product


class DuplicateSKUError(Exception):
    """A product already exists with this SKU."""


class InsufficientStockError(Exception):
    """A stock adjustment would make the quantity negative."""


class ProductRepository:
    """Own product snapshots, including all initial and subsequent balance writes."""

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
