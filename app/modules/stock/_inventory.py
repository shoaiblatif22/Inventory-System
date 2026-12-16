"""Stock-owned in-memory inventory storage."""

from threading import Lock

from app.modules.catalogue.service import Product, ProductChanges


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

    def list_all(
        self, *, sku: str | None = None, archived: bool | None = None,
        limit: int = 50, offset: int = 0,
    ) -> list[Product]:
        with self._lock:
            matching = [
                self._products[key] for key in sorted(self._products)
                if sku in (None, key)
                and archived in (None, self._products[key].archived)
            ]
        return matching[offset:offset + limit]

    def get(self, sku: str) -> Product:
        with self._lock:
            return self._products[sku]

    def update(self, sku: str, changes: ProductChanges) -> Product:
        with self._lock:
            updated = self._products[sku].model_copy(
                update=changes.model_dump(exclude_none=True)
            )
            self._products[sku] = updated
            return updated

    def adjust_stock(self, sku: str, delta: int) -> Product:
        with self._lock:
            product = self._products[sku]
            quantity = product.quantity + delta
            if quantity < 0:
                raise InsufficientStockError(sku)
            updated = product.model_copy(update={"quantity": quantity})
            self._products[sku] = updated
            return updated
