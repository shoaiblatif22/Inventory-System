"""Stock levels and movements in the stock database, within the caller's shop-scoped (RLS)
transaction. Quantities change only through one atomic UPDATE or upsert, never by reading the
value into Python and writing it back, so concurrent sales can't lose an update."""

from typing import override

from sqlalchemy import Connection, text

from app.modules.stock.interfaces import StockStore
from app.modules.stock.models import MovementKind, StockMovement


class StockRepository(StockStore):
    """Implements StockStore on PostgreSQL: stock_levels plus the append-only stock_movements."""

    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    @override
    def quantities(self, skus: list[str]) -> dict[str, int]:
        rows = self._connection.execute(text("""
            SELECT sku, quantity_on_hand FROM public.stock_levels WHERE sku = ANY(:skus)
        """), {"skus": skus})
        return {sku: quantity for sku, quantity in rows}

    @override
    def adjust(
        self, sku: str, delta: int, kind: MovementKind, note: str | None = None,
    ) -> int | None:
        quantity = self._apply(sku, delta)
        if quantity is not None and delta != 0:
            self._connection.execute(text("""
                INSERT INTO public.stock_movements (sku, kind, quantity_change, note)
                VALUES (:sku, :kind, :delta, :note)
            """), {"sku": sku, "kind": kind, "delta": delta, "note": note})
        return quantity

    @override
    def movements(self, sku: str, *, limit: int, offset: int) -> list[StockMovement]:
        rows = self._connection.execute(text("""
            SELECT kind, quantity_change, note, created_at FROM public.stock_movements
            WHERE sku = :sku ORDER BY id DESC LIMIT :limit OFFSET :offset
        """), {"sku": sku, "limit": limit, "offset": offset}).mappings()
        return [StockMovement.model_validate(dict(row)) for row in rows]

    def _apply(self, sku: str, delta: int) -> int | None:
        quantity: int | None = self._connection.execute(text("""
            UPDATE public.stock_levels
            SET quantity_on_hand = quantity_on_hand + :delta, updated_at = now()
            WHERE sku = :sku AND quantity_on_hand + :delta >= 0
            RETURNING quantity_on_hand
        """), {"sku": sku, "delta": delta}).scalar_one_or_none()
        if quantity is not None or delta < 0:
            return quantity
        # First stock for this product. A concurrent first adjustment adds to its row.
        added: int = self._connection.execute(text("""
            INSERT INTO public.stock_levels (sku, quantity_on_hand) VALUES (:sku, :delta)
            ON CONFLICT (organisation_id, sku) DO UPDATE SET
                quantity_on_hand = stock_levels.quantity_on_hand + EXCLUDED.quantity_on_hand,
                updated_at = now()
            RETURNING quantity_on_hand
        """), {"sku": sku, "delta": delta}).scalar_one()
        return added

    @override
    def has_record(self, sku: str) -> bool:
        found: bool = self._connection.execute(text("""
            SELECT EXISTS (SELECT 1 FROM public.stock_levels WHERE sku = :sku)
        """), {"sku": sku}).scalar_one()
        return found
