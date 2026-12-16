"""Stock-owned product persistence within the caller's RLS transaction."""

from sqlalchemy import Connection, Row, text

from app.modules.catalogue.service import Product, ProductChanges, VatRate
from app.modules.stock._inventory import DuplicateSKUError, InsufficientStockError

_COLUMNS = """
    sku, name, quantity_on_hand, price_pence, vat_rate_code, archived_at IS NOT NULL
"""


class ShopRequiredError(Exception):
    """No organisation is visible to this request."""


def _product(row: Row[str, str, int, int | None, str, bool]) -> Product:
    return Product(
        sku=row[0], name=row[1], quantity=row[2],
        price_pence=row[3], vat_rate=VatRate(row[4]), archived=row[5],
    )


class PostgresProductRepository:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    def create(self, product: Product) -> Product:
        shop = self._connection.execute(
            text("SELECT id FROM public.organisations")
        ).scalar_one_or_none()
        if shop is None:
            raise ShopRequiredError
        row = self._connection.execute(text(f"""
            INSERT INTO public.products
                (organisation_id, sku, name, quantity_on_hand, price_pence, vat_rate_code,
                 archived_at)
            VALUES (:shop, :sku, :name, :quantity, :price_pence, :vat_rate,
                    CASE WHEN :archived THEN now() END)
            ON CONFLICT (organisation_id, sku) DO NOTHING
            RETURNING {_COLUMNS}
        """), {"shop": shop, **product.model_dump(mode="json")}).one_or_none()
        if row is None:
            raise DuplicateSKUError(product.sku)
        return _product(row)

    def list_all(
        self, *, sku: str | None = None, archived: bool | None = None,
        limit: int = 50, offset: int = 0,
    ) -> list[Product]:
        return [_product(row) for row in self._connection.execute(text(f"""
            SELECT {_COLUMNS} FROM public.products
            WHERE (CAST(:sku AS text) IS NULL OR sku = :sku)
              AND (CAST(:archived AS boolean) IS NULL OR (archived_at IS NOT NULL) = :archived)
            ORDER BY sku LIMIT :limit OFFSET :offset
        """), {"sku": sku, "archived": archived, "limit": limit, "offset": offset})]

    def get(self, sku: str) -> Product:
        row = self._connection.execute(text(f"""
            SELECT {_COLUMNS} FROM public.products WHERE sku = :sku
        """), {"sku": sku}).one_or_none()
        if row is None:
            raise KeyError(sku)
        return _product(row)

    def update(self, sku: str, changes: ProductChanges) -> Product:
        row = self._connection.execute(text(f"""
            UPDATE public.products SET
                name = COALESCE(CAST(:name AS text), name),
                price_pence = COALESCE(CAST(:price_pence AS integer), price_pence),
                vat_rate_code = COALESCE(CAST(:vat_rate AS text), vat_rate_code),
                archived_at = CASE CAST(:archived AS boolean)
                    WHEN true THEN COALESCE(archived_at, now())
                    WHEN false THEN NULL
                    ELSE archived_at
                END,
                updated_at = now()
            WHERE sku = :sku
            RETURNING {_COLUMNS}
        """), {"sku": sku, **changes.model_dump(mode="json")}).one_or_none()
        if row is None:
            raise KeyError(sku)
        return _product(row)

    def adjust_stock(self, sku: str, delta: int) -> Product:
        row = self._connection.execute(text(f"""
            UPDATE public.products SET quantity_on_hand = quantity_on_hand + :delta
            WHERE sku = :sku AND quantity_on_hand + :delta >= 0
            RETURNING {_COLUMNS}
        """), {"sku": sku, "delta": delta}).one_or_none()
        if row is None:
            self.get(sku)  # Raise KeyError instead if the SKU is not visible.
            raise InsufficientStockError(sku)
        return _product(row)
