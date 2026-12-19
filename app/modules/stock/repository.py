"""Stock levels and movements in the stock database, within the caller's shop-scoped (RLS)
transaction. Quantities change only through one atomic UPDATE or upsert, never by reading the
value into Python and writing it back, so concurrent sales can't lose an update."""

from datetime import date
from typing import override
from uuid import UUID

from sqlalchemy import Connection, RowMapping, text

from app.modules.stock.interfaces import SaleStore, StockStore, StockTakeStore
from app.modules.stock.models import (
    EmptySaleError,
    MovementKind,
    NewSaleLine,
    PaymentMethod,
    Sale,
    SaleClosedError,
    SaleCompletedError,
    SaleLine,
    ScanResult,
    SoldLine,
    StockMovement,
    StockTake,
    StockTakeAdjustment,
    StockTakeClosedError,
    StockTakeCompletion,
    StockTakeCount,
    UnknownSaleLineError,
)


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
            SELECT kind, quantity_change, note, created_at, stock_take_id
            FROM public.stock_movements
            WHERE sku = :sku ORDER BY id DESC LIMIT :limit OFFSET :offset
        """), {"sku": sku, "limit": limit, "offset": offset}).mappings()
        return [StockMovement.model_validate(dict(row)) for row in rows]

    def _apply(self, sku: str, delta: int) -> int | None:
        quantity: int | None = self._connection.execute(text("""
            UPDATE public.stock_levels
            SET quantity_on_hand = quantity_on_hand + :delta, updated_at = now()
            WHERE sku = :sku AND (:delta >= 0 OR quantity_on_hand + :delta >= 0)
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
    def below_zero(self) -> dict[str, int]:
        rows = self._connection.execute(text("""
            SELECT sku, quantity_on_hand FROM public.stock_levels
            WHERE quantity_on_hand < 0 ORDER BY sku
        """))
        return {sku: quantity for sku, quantity in rows}

    @override
    def has_record(self, sku: str) -> bool:
        found: bool = self._connection.execute(text("""
            SELECT EXISTS (SELECT 1 FROM public.stock_levels WHERE sku = :sku)
        """), {"sku": sku}).scalar_one()
        return found


_STOCK_TAKE = "id, status, started_at, ended_at"


class StockTakeRepository(StockTakeStore):
    """Implements StockTakeStore on PostgreSQL. Scans lock their stock take row (FOR SHARE)
    and cancelling updates it, so a scan can't land in a stock take as it closes."""

    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    def _with_counts(self, row: RowMapping) -> StockTake:
        counts = self._connection.execute(text("""
            SELECT sku, counted FROM public.stock_take_counts
            WHERE stock_take_id = :id ORDER BY sku
        """), {"id": row["id"]}).mappings()
        return StockTake.model_validate(
            {**row, "counts": [StockTakeCount.model_validate(dict(c)) for c in counts]},
        )

    @override
    def has_shop(self) -> bool:
        shop = self._connection.execute(text("SELECT public.current_organisation_id()"))
        return shop.scalar_one() is not None

    @override
    def start(self) -> StockTake | UUID:
        started = self._connection.execute(text(f"""
            INSERT INTO public.stock_takes DEFAULT VALUES
            ON CONFLICT (organisation_id) WHERE status = 'open' DO NOTHING
            RETURNING {_STOCK_TAKE}
        """)).mappings().one_or_none()
        if started is not None:
            return StockTake.model_validate(dict(started))
        open_id: UUID = self._connection.execute(text(
            "SELECT id FROM public.stock_takes WHERE status = 'open'"
        )).scalar_one()
        return open_id

    @override
    def get(self, stock_take_id: UUID) -> StockTake | None:
        row = self._connection.execute(text(
            f"SELECT {_STOCK_TAKE} FROM public.stock_takes WHERE id = :id"
        ), {"id": stock_take_id}).mappings().one_or_none()
        return None if row is None else self._with_counts(row)

    @override
    def cancel(self, stock_take_id: UUID) -> StockTake | None:
        row = self._connection.execute(text(f"""
            UPDATE public.stock_takes SET status = 'cancelled', ended_at = now()
            WHERE id = :id AND status = 'open'
            RETURNING {_STOCK_TAKE}
        """), {"id": stock_take_id}).mappings().one_or_none()
        return None if row is None else self._with_counts(row)

    @override
    def scan(self, stock_take_id: UUID, scan_id: UUID, sku: str, units: int) -> ScanResult | None:
        status = self._connection.execute(text(
            "SELECT status FROM public.stock_takes WHERE id = :id FOR SHARE"
        ), {"id": stock_take_id}).scalar_one_or_none()
        if status is None:
            return None
        params = {"take": stock_take_id, "scan": scan_id, "sku": sku, "units": units}
        replay = self._previous_scan(params)
        if replay is not None:
            return replay
        if status != "open":
            raise StockTakeClosedError(stock_take_id)
        counted: int = self._connection.execute(text("""
            INSERT INTO public.stock_take_counts (stock_take_id, sku, counted)
            VALUES (:take, :sku, :units)
            ON CONFLICT (stock_take_id, sku) DO UPDATE SET
                counted = stock_take_counts.counted + EXCLUDED.counted, updated_at = now()
            RETURNING counted
        """), params).scalar_one()
        recorded = self._connection.execute(text("""
            INSERT INTO public.stock_take_scans (stock_take_id, scan_id, sku, units, counted)
            VALUES (:take, :scan, :sku, :units, :counted)
            ON CONFLICT (stock_take_id, scan_id) DO NOTHING
            RETURNING scan_id
        """), {**params, "counted": counted}).scalar_one_or_none()
        if recorded is None:
            # The same scan_id arrived concurrently and won: undo this count, replay that one.
            self._connection.execute(text("""
                UPDATE public.stock_take_counts SET counted = counted - :units
                WHERE stock_take_id = :take AND sku = :sku
            """), params)
            return self._previous_scan(params)
        return ScanResult(scan_id=scan_id, sku=sku, units_added=units, counted=counted)

    def _previous_scan(self, params: dict[str, object]) -> ScanResult | None:
        row = self._connection.execute(text("""
            SELECT scan_id, sku, units AS units_added, counted FROM public.stock_take_scans
            WHERE stock_take_id = :take AND scan_id = :scan
        """), params).mappings().one_or_none()
        return None if row is None else ScanResult.model_validate(dict(row))

    @override
    def complete(self, stock_take_id: UUID, *, full_count: bool) -> StockTakeCompletion | None:
        status = self._connection.execute(text(
            "SELECT status FROM public.stock_takes WHERE id = :id FOR UPDATE"
        ), {"id": stock_take_id}).scalar_one_or_none()
        if status is None:
            return None
        if status == "cancelled":
            raise StockTakeClosedError(stock_take_id)
        if status == "open":
            for sku, counted in self._targets(stock_take_id, full_count):
                self._set_count(stock_take_id, sku, counted)
            self._connection.execute(text("""
                UPDATE public.stock_takes SET status = 'completed', ended_at = now()
                WHERE id = :id
            """), {"id": stock_take_id})
        stock_take = self.get(stock_take_id)
        assert stock_take is not None
        adjustments = self._connection.execute(text("""
            SELECT sku, quantity_change FROM public.stock_movements
            WHERE stock_take_id = :id ORDER BY sku
        """), {"id": stock_take_id}).mappings()
        return StockTakeCompletion(
            stock_take=stock_take,
            adjustments=[StockTakeAdjustment.model_validate(dict(a)) for a in adjustments],
        )

    def _targets(self, stock_take_id: UUID, full_count: bool) -> list[tuple[str, int | None]]:
        """The products to set: each counted product with its count, and with a full count,
        each stocked product that wasn't scanned (None: it goes to zero)."""
        rows = self._connection.execute(text("""
            SELECT sku, counted FROM public.stock_take_counts WHERE stock_take_id = :id
            UNION ALL
            SELECT levels.sku, NULL FROM public.stock_levels levels
            WHERE :full_count AND levels.quantity_on_hand > 0 AND NOT EXISTS (
                SELECT FROM public.stock_take_counts counts
                WHERE counts.stock_take_id = :id AND counts.sku = levels.sku
            )
            ORDER BY 1
        """), {"id": stock_take_id, "full_count": full_count})
        return [(sku, counted) for sku, counted in rows]

    def _set_count(self, stock_take_id: UUID, sku: str, counted: int | None) -> None:
        """Set the product to its count plus the non-count movements (sales, deliveries,
        adjustments) made since it was last scanned, never below zero, with one count
        movement for the change. The stock level row is locked before anything is read, so a
        sale either commits first and is included, or waits until completion commits."""
        self._connection.execute(text("""
            INSERT INTO public.stock_levels (sku) VALUES (:sku)
            ON CONFLICT (organisation_id, sku) DO NOTHING
        """), {"sku": sku})
        current: int = self._connection.execute(text("""
            SELECT quantity_on_hand FROM public.stock_levels WHERE sku = :sku FOR UPDATE
        """), {"sku": sku}).scalar_one()
        target = 0
        if counted is not None:
            since: int = self._connection.execute(text("""
                SELECT COALESCE(sum(moves.quantity_change), 0) FROM public.stock_movements moves
                JOIN public.stock_take_counts counts
                  ON counts.stock_take_id = :take AND counts.sku = moves.sku
                WHERE moves.sku = :sku AND moves.kind <> 'count'
                  AND moves.created_at > counts.updated_at
            """), {"sku": sku, "take": stock_take_id}).scalar_one()
            target = max(0, counted + since)
        if target == current:
            return
        params = {"sku": sku, "change": target - current, "take": stock_take_id}
        self._connection.execute(text("""
            UPDATE public.stock_levels
            SET quantity_on_hand = quantity_on_hand + :change, updated_at = now()
            WHERE sku = :sku
        """), params)
        self._connection.execute(text("""
            INSERT INTO public.stock_movements (sku, kind, quantity_change, stock_take_id)
            VALUES (:sku, 'count', :change, :take)
        """), params)


_SALE = "id, status, opened_at, closed_at, payment_method"
_SALE_LINE = """id, scan_id, sku, name, units, unit_price_pence, vat_rate,
    units * unit_price_pence AS line_total_pence"""


class SaleRepository(SaleStore):
    """Implements SaleStore on PostgreSQL. Adding a line locks the sale row (FOR SHARE), and
    closing a sale updates it, so a line can't land in a sale as it closes."""

    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    def _with_lines(self, row: RowMapping) -> Sale:
        lines = [SaleLine.model_validate(dict(line)) for line in self._connection.execute(text(
            f"SELECT {_SALE_LINE} FROM public.sale_lines "
            "WHERE sale_id = :id AND removed_at IS NULL ORDER BY created_at, id"
        ), {"id": row["id"]}).mappings()]
        return Sale.model_validate({
            **row, "lines": lines, "total_pence": sum(line.line_total_pence for line in lines),
        })

    @override
    def has_shop(self) -> bool:
        shop = self._connection.execute(text("SELECT public.current_organisation_id()"))
        return shop.scalar_one() is not None

    @override
    def open(self) -> Sale:
        row = self._connection.execute(text(
            f"INSERT INTO public.sales DEFAULT VALUES RETURNING {_SALE}"
        )).mappings().one()
        return Sale.model_validate(dict(row))

    @override
    def get(self, sale_id: UUID) -> Sale | None:
        row = self._connection.execute(text(
            f"SELECT {_SALE} FROM public.sales WHERE id = :id"
        ), {"id": sale_id}).mappings().one_or_none()
        return None if row is None else self._with_lines(row)

    @override
    def add_line(self, sale_id: UUID, line: NewSaleLine) -> SaleLine | None:
        status = self._connection.execute(text(
            "SELECT status FROM public.sales WHERE id = :id FOR SHARE"
        ), {"id": sale_id}).scalar_one_or_none()
        if status is None:
            return None
        params = {"sale": sale_id, **line.model_dump(mode="json")}
        replay = self._line_for_scan(params)
        if replay is not None:
            return replay
        if status != "open":
            raise SaleClosedError(sale_id)
        added = self._connection.execute(text(f"""
            INSERT INTO public.sale_lines
                (sale_id, scan_id, sku, name, units, unit_price_pence, vat_rate)
            VALUES (:sale, :scan_id, :sku, :name, :units, :unit_price_pence, :vat_rate)
            ON CONFLICT (sale_id, scan_id) DO NOTHING
            RETURNING {_SALE_LINE}
        """), params).mappings().one_or_none()
        if added is None:  # the same scan_id arrived concurrently and won
            return self._line_for_scan(params)
        return SaleLine.model_validate(dict(added))

    def _line_for_scan(self, params: dict[str, object]) -> SaleLine | None:
        row = self._connection.execute(text(
            f"SELECT {_SALE_LINE} FROM public.sale_lines WHERE sale_id = :sale AND scan_id = :scan_id"
        ), params).mappings().one_or_none()
        return None if row is None else SaleLine.model_validate(dict(row))

    @override
    def complete(self, sale_id: UUID, payment_method: PaymentMethod) -> Sale | None:
        status = self._connection.execute(text(
            "SELECT status FROM public.sales WHERE id = :id FOR UPDATE"
        ), {"id": sale_id}).scalar_one_or_none()
        if status is None:
            return None
        if status == "cancelled":
            raise SaleClosedError(sale_id)
        if status == "open":
            lines = self._connection.execute(text("""
                SELECT sku, units FROM public.sale_lines
                WHERE sale_id = :id AND removed_at IS NULL
                ORDER BY sku, created_at, id
            """), {"id": sale_id}).all()
            if not lines:
                raise EmptySaleError(sale_id)
            for sku, units in lines:  # in SKU order, so two tills can't deadlock
                self._take_out(sale_id, sku, units)
            self._connection.execute(text("""
                UPDATE public.sales SET status = 'completed', closed_at = now(),
                    payment_method = :method
                WHERE id = :id
            """), {"id": sale_id, "method": payment_method})
        return self.get(sale_id)

    @override
    def remove_line(self, sale_id: UUID, line_id: UUID) -> Sale | None:
        status = self._connection.execute(text(
            "SELECT status FROM public.sales WHERE id = :id FOR SHARE"
        ), {"id": sale_id}).scalar_one_or_none()
        if status is None:
            return None
        params = {"sale": sale_id, "line": line_id}
        removed = self._connection.execute(text(
            "SELECT removed_at IS NOT NULL FROM public.sale_lines "
            "WHERE sale_id = :sale AND id = :line"
        ), params).scalar_one_or_none()
        if removed is None:
            raise UnknownSaleLineError(line_id)
        if not removed:
            if status != "open":
                raise SaleClosedError(sale_id)
            self._connection.execute(text(
                "UPDATE public.sale_lines SET removed_at = now() "
                "WHERE sale_id = :sale AND id = :line AND removed_at IS NULL"
            ), params)
        return self.get(sale_id)

    @override
    def cancel(self, sale_id: UUID) -> Sale | None:
        status = self._connection.execute(text(
            "SELECT status FROM public.sales WHERE id = :id FOR UPDATE"
        ), {"id": sale_id}).scalar_one_or_none()
        if status is None:
            return None
        if status == "completed":
            raise SaleCompletedError(sale_id)
        if status == "open":
            self._connection.execute(text(
                "UPDATE public.sales SET status = 'cancelled', closed_at = now() WHERE id = :id"
            ), {"id": sale_id})
        return self.get(sale_id)

    @override
    def sold_lines(self, business_date: date, time_zone: str) -> list[SoldLine]:
        rows = self._connection.execute(text("""
            SELECT s.id AS sale_id, s.payment_method, l.vat_rate,
                l.units * l.unit_price_pence AS line_total_pence
            FROM public.sales AS s
            JOIN public.sale_lines AS l ON l.sale_id = s.id AND l.removed_at IS NULL
            WHERE s.status = 'completed'
              AND s.closed_at >= CAST(:day AS timestamp) AT TIME ZONE :zone
              AND s.closed_at < (CAST(:day AS timestamp) + interval '1 day') AT TIME ZONE :zone
            ORDER BY s.closed_at, l.created_at, l.id
        """), {"day": business_date, "zone": time_zone}).mappings()
        return [SoldLine.model_validate(dict(row)) for row in rows]

    def _take_out(self, sale_id: UUID, sku: str, units: int) -> None:
        """One sale movement for the line. Stock may go below zero: the item was in the
        customer's hand, so the record was wrong and the product needs a recount."""
        params = {"sku": sku, "change": -units, "sale": sale_id}
        self._connection.execute(text("""
            INSERT INTO public.stock_levels (sku, quantity_on_hand) VALUES (:sku, :change)
            ON CONFLICT (organisation_id, sku) DO UPDATE SET
                quantity_on_hand = stock_levels.quantity_on_hand + EXCLUDED.quantity_on_hand,
                updated_at = now()
        """), params)
        self._connection.execute(text("""
            INSERT INTO public.stock_movements (sku, kind, quantity_change, sale_id)
            VALUES (:sku, 'sale', :change, :sale)
        """), params)
