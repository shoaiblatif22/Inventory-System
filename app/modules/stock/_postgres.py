"""Stock-owned product persistence within the caller's RLS transaction."""

from sqlalchemy import Connection, Row, text

from app.modules.catalogue.service import Product
from app.modules.stock._inventory import DuplicateSKUError, InsufficientStockError


class ShopRequiredError(Exception):
    """No organisation is visible to this request."""


def _product(row: Row[tuple[str, str, int]]) -> Product:
    return Product(sku=row[0], name=row[1], quantity=row[2])


class PostgresProductRepository:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    def create(self, product: Product) -> Product:
        shop = self._connection.execute(
            text("SELECT id FROM public.organisations")
        ).scalar_one_or_none()
        if shop is None:
            raise ShopRequiredError
        row = self._connection.execute(text("""
            INSERT INTO public.products (organisation_id, sku, name, quantity_on_hand)
            VALUES (:shop, :sku, :name, :quantity)
            ON CONFLICT (organisation_id, sku) DO NOTHING
            RETURNING sku, name, quantity_on_hand
        """), {"shop": shop, **product.model_dump()}).one_or_none()
        if row is None:
            raise DuplicateSKUError(product.sku)
        return _product(row)

    def list_all(self) -> list[Product]:
        return [_product(row) for row in self._connection.execute(text("""
            SELECT sku, name, quantity_on_hand FROM public.products ORDER BY sku
        """))]

    def get(self, sku: str) -> Product:
        row = self._connection.execute(text("""
            SELECT sku, name, quantity_on_hand FROM public.products WHERE sku = :sku
        """), {"sku": sku}).one_or_none()
        if row is None:
            raise KeyError(sku)
        return _product(row)

    def adjust_stock(self, sku: str, delta: int) -> Product:
        row = self._connection.execute(text("""
            UPDATE public.products SET quantity_on_hand = quantity_on_hand + :delta
            WHERE sku = :sku AND quantity_on_hand + :delta >= 0
            RETURNING sku, name, quantity_on_hand
        """), {"sku": sku, "delta": delta}).one_or_none()
        if row is None:
            self.get(sku)  # Raise KeyError instead if the SKU is not visible.
            raise InsufficientStockError(sku)
        return _product(row)
