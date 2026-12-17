"""Stock-owned product persistence within the caller's RLS transaction."""

from uuid import UUID

from sqlalchemy import Connection, Row, text

from app.modules.catalogue.service import Product, ProductChanges, VatRate

_COLUMNS = """
    sku, name, quantity_on_hand, price_pence, vat_rate_code, archived_at IS NOT NULL
"""


def _product(row: Row[str, str, int, int | None, str, bool]) -> Product:
    return Product(
        sku=row[0], name=row[1], quantity=row[2],
        price_pence=row[3], vat_rate=VatRate(row[4]), archived=row[5],
    )


class ProductRepository:
    """Implements the stock service's ProductStore on PostgreSQL."""

    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    def current_shop(self) -> UUID | None:
        shop: UUID | None = self._connection.execute(
            text("SELECT id FROM public.organisations")
        ).scalar_one_or_none()
        return shop

    def create(self, shop: UUID, product: Product) -> Product | None:
        row = self._connection.execute(text(f"""
            INSERT INTO public.products
                (organisation_id, sku, name, quantity_on_hand, price_pence, vat_rate_code,
                 archived_at)
            VALUES (:shop, :sku, :name, :quantity, :price_pence, :vat_rate,
                    CASE WHEN :archived THEN now() END)
            ON CONFLICT (organisation_id, sku) DO NOTHING
            RETURNING {_COLUMNS}
        """), {"shop": shop, **product.model_dump(mode="json")}).one_or_none()
        return None if row is None else _product(row)

    def list_all(
        self, *, sku: str | None = None, archived: bool | None = None,
        limit: int = 50, offset: int = 0, search: str | None = None,
    ) -> list[Product]:
        return [_product(row) for row in self._connection.execute(text(f"""
            SELECT {_COLUMNS} FROM public.products
            WHERE (CAST(:sku AS text) IS NULL OR sku = :sku)
              AND (CAST(:archived AS boolean) IS NULL OR (archived_at IS NOT NULL) = :archived)
              AND (CAST(:search AS text) IS NULL
                   OR strpos(lower(sku), lower(:search)) > 0
                   OR strpos(lower(name), lower(:search)) > 0)
            ORDER BY sku LIMIT :limit OFFSET :offset
        """), {
            "sku": sku, "archived": archived, "search": search, "limit": limit, "offset": offset,
        })]

    def get(self, sku: str) -> Product | None:
        row = self._connection.execute(text(f"""
            SELECT {_COLUMNS} FROM public.products WHERE sku = :sku
        """), {"sku": sku}).one_or_none()
        return None if row is None else _product(row)

    def update(self, sku: str, changes: ProductChanges) -> Product | None:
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
        return None if row is None else _product(row)

    def adjust_stock(self, sku: str, delta: int) -> Product | None:
        row = self._connection.execute(text(f"""
            UPDATE public.products SET quantity_on_hand = quantity_on_hand + :delta
            WHERE sku = :sku AND quantity_on_hand + :delta >= 0
            RETURNING {_COLUMNS}
        """), {"sku": sku, "delta": delta}).one_or_none()
        return None if row is None else _product(row)

    def has_history(self, sku: str) -> bool | None:
        # FOR UPDATE blocks new sale lines or movements for this product until commit.
        history: bool | None = self._connection.execute(text("""
            SELECT EXISTS (SELECT 1 FROM public.sale_lines l WHERE l.product_id = p.id)
                OR EXISTS (SELECT 1 FROM public.stock_movements m WHERE m.product_id = p.id)
                OR EXISTS (SELECT 1 FROM public.stock_take_counts c WHERE c.product_id = p.id)
            FROM public.products p WHERE p.sku = :sku
            FOR UPDATE OF p
        """), {"sku": sku}).scalar_one_or_none()
        return history

    def delete(self, sku: str) -> None:
        self._connection.execute(text("DELETE FROM public.products WHERE sku = :sku"), {"sku": sku})
