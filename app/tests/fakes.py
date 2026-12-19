"""In-memory stand-ins for the catalogue and stock stores, for tests without PostgreSQL."""

from datetime import UTC, datetime
from uuid import UUID, uuid4

from app.modules.catalogue.service import (
    Barcode,
    BarcodeService,
    BarcodeStore,
    Product,
    ProductCatalogue,
    ProductChanges,
    ProductStore,
    ScannedProduct,
)
from app.modules.stock.service import MovementKind, ProductService, StockMovement, StockStore


class InMemoryProductStore(ProductStore):
    """Catalogue products. Quantities are the stock store's, so they are not kept here."""

    def __init__(self, shop: UUID | None = None) -> None:
        self.shop = shop or uuid4()
        self._products: dict[str, Product] = {}

    def current_shop(self) -> UUID | None:
        return self.shop

    def create(self, shop: UUID, product: Product) -> Product | None:
        if product.sku in self._products:
            return None
        self._products[product.sku] = Product.model_validate(
            product.model_dump(exclude={"quantity"}),
        )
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

    def delete(self, sku: str) -> bool:
        return self._products.pop(sku, None) is not None


class InMemoryStockStore(StockStore):
    def __init__(self) -> None:
        self.levels: dict[str, int] = {}
        self.recorded: list[tuple[str, StockMovement]] = []

    def quantities(self, skus: list[str]) -> dict[str, int]:
        return {sku: self.levels[sku] for sku in skus if sku in self.levels}

    def adjust(
        self, sku: str, delta: int, kind: MovementKind, note: str | None = None,
    ) -> int | None:
        quantity = self.levels.get(sku, 0) + delta
        if quantity < 0:
            return None
        self.levels[sku] = quantity
        if delta:
            self.recorded.append((sku, StockMovement(
                kind=kind, quantity_change=delta, note=note, created_at=datetime.now(UTC),
            )))
        return quantity

    def movements(self, sku: str, *, limit: int, offset: int) -> list[StockMovement]:
        newest_first = [movement for key, movement in reversed(self.recorded) if key == sku]
        return newest_first[offset:offset + limit]

    @property
    def changes(self) -> list[tuple[str, str, int]]:
        """(sku, kind, quantity change) per movement, oldest first."""
        return [(sku, m.kind, m.quantity_change) for sku, m in self.recorded]

    def below_zero(self) -> dict[str, int]:
        return {sku: quantity for sku, quantity in sorted(self.levels.items()) if quantity < 0}

    def has_record(self, sku: str) -> bool:
        return sku in self.levels


class InMemoryBarcodeStore(BarcodeStore):
    def __init__(self, products: InMemoryProductStore) -> None:
        self._products = products
        self._ids: dict[UUID, str] = {}
        self._owners: dict[str, str] = {}  # barcode -> SKU

    def product_id(self, sku: str) -> UUID | None:
        if not self._products.get(sku):
            return None
        found = next((key for key, value in self._ids.items() if value == sku), uuid4())
        self._ids[found] = sku
        return found

    def add(self, product_id: UUID, barcode: Barcode) -> bool:
        if barcode.value in self._owners:
            return False
        self._owners[barcode.value] = self._ids[product_id]
        return True

    def owner_name(self, value: str) -> str | None:
        product = self._products.get(self._owners[value])
        return product.name if product else None

    def list_for(self, product_id: UUID) -> list[Barcode]:
        sku = self._ids[product_id]
        return [Barcode(value=value) for value, owner in self._owners.items() if owner == sku]

    def remove(self, product_id: UUID, value: str) -> bool:
        if self._owners.get(value) != self._ids[product_id]:
            return False
        del self._owners[value]
        return True

    def lookup(self, value: str) -> ScannedProduct | None:
        sku = self._owners.get(value)
        product = self._products.get(sku) if sku else None
        return ScannedProduct(barcode=value, units_per_scan=1, product=product) if product else None


def product_service(
    products: InMemoryProductStore, stock: InMemoryStockStore,
    barcodes: InMemoryBarcodeStore | None = None,
) -> ProductService:
    return ProductService(
        ProductCatalogue(products),
        BarcodeService(barcodes or InMemoryBarcodeStore(products)),
        stock,
    )
