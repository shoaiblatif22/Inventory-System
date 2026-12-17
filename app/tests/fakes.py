"""In-memory stand-in for the stock ProductStore, for tests without PostgreSQL."""

from uuid import UUID, uuid4

from app.modules.catalogue.service import Product, ProductChanges


class InMemoryProductStore:
    def __init__(self, shop: UUID | None = None) -> None:
        self.shop = shop or uuid4()
        self._products: dict[str, Product] = {}
        self.history: set[str] = set()

    def current_shop(self) -> UUID | None:
        return self.shop

    def create(self, shop: UUID, product: Product) -> Product | None:
        if product.sku in self._products:
            return None
        self._products[product.sku] = Product.model_validate(product.model_dump())
        return self._products[product.sku]

    def list_all(
        self, *, sku: str | None, archived: bool | None, limit: int, offset: int,
        search: str | None = None,
    ) -> list[Product]:
        needle = (search or "").lower()
        matching = [
            product for key, product in sorted(self._products.items())
            if sku in (None, key) and archived in (None, product.archived)
            and (needle in key.lower() or needle in product.name.lower())
        ]
        return matching[offset:offset + limit]

    def get(self, sku: str) -> Product | None:
        return self._products.get(sku)

    def update(self, sku: str, changes: ProductChanges) -> Product | None:
        if sku not in self._products:
            return None
        updated = self._products[sku].model_copy(update=changes.model_dump(exclude_none=True))
        self._products[sku] = updated
        return updated

    def adjust_stock(self, sku: str, delta: int) -> Product | None:
        product = self._products.get(sku)
        if product is None or product.quantity + delta < 0:
            return None
        self._products[sku] = product.model_copy(update={"quantity": product.quantity + delta})
        return self._products[sku]

    def has_history(self, sku: str) -> bool | None:
        return None if sku not in self._products else sku in self.history

    def delete(self, sku: str) -> None:
        self._products.pop(sku, None)
