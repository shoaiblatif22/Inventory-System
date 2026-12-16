"""Barcode persistence within the caller's shop-scoped (RLS) transaction."""

from uuid import UUID

from sqlalchemy import Connection, text

from app.modules.catalogue.models import Barcode, BarcodeKind, Product, ScannedProduct, VatRate


class BarcodeRepository:
    """Implements the catalogue BarcodeStore on PostgreSQL."""

    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    def product_id(self, sku: str) -> UUID | None:
        product_id: UUID | None = self._connection.execute(
            text("SELECT id FROM public.products WHERE sku = :sku"), {"sku": sku},
        ).scalar_one_or_none()
        return product_id

    def add(self, product_id: UUID, barcode: Barcode) -> bool:
        row = self._connection.execute(text("""
            INSERT INTO public.product_identifiers
                (organisation_id, value, product_id, kind, units_per_scan)
            SELECT organisation_id, :value, id, :kind, :units_per_scan
            FROM public.products WHERE id = :product_id
            ON CONFLICT (organisation_id, value) DO NOTHING
            RETURNING value
        """), {"product_id": product_id, **barcode.model_dump(mode="json")}).first()
        return row is not None

    def owner_name(self, value: str) -> str | None:
        name: str | None = self._connection.execute(text("""
            SELECT p.name FROM public.product_identifiers i
            JOIN public.products p ON p.organisation_id = i.organisation_id AND p.id = i.product_id
            WHERE i.value = :value
        """), {"value": value}).scalar_one_or_none()
        return name

    def list_for(self, product_id: UUID) -> list[Barcode]:
        rows = self._connection.execute(text("""
            SELECT value, kind, units_per_scan FROM public.product_identifiers
            WHERE product_id = :product_id ORDER BY created_at, value
        """), {"product_id": product_id})
        return [Barcode(value=r[0], kind=BarcodeKind(r[1]), units_per_scan=r[2]) for r in rows]

    def remove(self, product_id: UUID, value: str) -> bool:
        row = self._connection.execute(text("""
            DELETE FROM public.product_identifiers
            WHERE product_id = :product_id AND value = :value RETURNING value
        """), {"product_id": product_id, "value": value}).first()
        return row is not None

    def lookup(self, value: str) -> ScannedProduct | None:
        """One index lookup on (organisation_id, value) and one on the product key."""
        row = self._connection.execute(text("""
            SELECT i.value, i.units_per_scan, p.sku, p.name, p.quantity_on_hand, p.price_pence,
                   p.vat_rate_code, p.archived_at IS NOT NULL
            FROM public.product_identifiers i
            JOIN public.products p ON p.organisation_id = i.organisation_id AND p.id = i.product_id
            WHERE i.value = :value
        """), {"value": value}).one_or_none()
        if row is None:
            return None
        return ScannedProduct(barcode=row[0], units_per_scan=row[1], product=Product(
            sku=row[2], name=row[3], quantity=row[4], price_pence=row[5],
            vat_rate=VatRate(row[6]), archived=row[7],
        ))
