"""Barcode and import persistence within the caller's shop-scoped (RLS) transaction."""

import json
from uuid import UUID

from sqlalchemy import Connection, text

from app.modules.catalogue.models import (
    Barcode,
    BarcodeKind,
    NewProduct,
    Product,
    ProductImport,
    ScannedProduct,
    UpsertResult,
    VatRate,
)
from app.platform.outbox import OutboxMessage, add_to_outbox

IMPORT_JOB = "catalogue.product_import"
_IMPORT_COLUMNS = """
    id, status, created_count AS created, updated_count AS updated,
    unchanged_count AS unchanged, rejected, error
"""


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


class ImportRepository:
    """Implements the catalogue ImportStore on PostgreSQL."""

    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    def start(self, source: str) -> ProductImport | None:
        row = self._connection.execute(text(f"""
            INSERT INTO public.product_imports (organisation_id, source)
            SELECT id, :source FROM public.organisations
            RETURNING {_IMPORT_COLUMNS}
        """), {"source": source}).mappings().one_or_none()
        if row is None:
            return None
        started = ProductImport.model_validate(dict(row))
        add_to_outbox(self._connection, OutboxMessage(
            exchange="jobs", routing_key=IMPORT_JOB, payload={"import_id": str(started.id)},
        ))
        return started

    def get(self, import_id: UUID) -> ProductImport | None:
        row = self._connection.execute(text(f"""
            SELECT {_IMPORT_COLUMNS} FROM public.product_imports WHERE id = :id
        """), {"id": import_id}).mappings().one_or_none()
        return None if row is None else ProductImport.model_validate(dict(row))

    def pending_source(self, import_id: UUID) -> str | None:
        source: str | None = self._connection.execute(text("""
            SELECT source FROM public.product_imports
            WHERE id = :id AND status = 'pending' FOR UPDATE
        """), {"id": import_id}).scalar_one_or_none()
        return source

    def barcode_owner(self, barcode: str) -> str | None:
        sku: str | None = self._connection.execute(text("""
            SELECT p.sku FROM public.product_identifiers i
            JOIN public.products p ON p.organisation_id = i.organisation_id AND p.id = i.product_id
            WHERE i.value = :value
        """), {"value": barcode}).scalar_one_or_none()
        return sku

    def upsert(self, product: NewProduct) -> UpsertResult:
        # xmax = 0 only on a freshly inserted row; no row back means nothing changed.
        inserted: bool | None = self._connection.execute(text("""
            INSERT INTO public.products (organisation_id, sku, name, price_pence, vat_rate_code)
            SELECT id, :sku, :name, :price_pence, :vat_rate FROM public.organisations
            ON CONFLICT (organisation_id, sku) DO UPDATE SET
                name = EXCLUDED.name, price_pence = EXCLUDED.price_pence,
                vat_rate_code = EXCLUDED.vat_rate_code, updated_at = now()
            WHERE (products.name, products.price_pence, products.vat_rate_code)
                IS DISTINCT FROM (EXCLUDED.name, EXCLUDED.price_pence, EXCLUDED.vat_rate_code)
            RETURNING xmax = 0
        """), product.model_dump(mode="json")).scalar_one_or_none()
        if inserted is None:
            return UpsertResult.UNCHANGED
        return UpsertResult.CREATED if inserted else UpsertResult.UPDATED

    def add_barcode(self, sku: str, barcode: str) -> None:
        self._connection.execute(text("""
            INSERT INTO public.product_identifiers (organisation_id, value, product_id, kind)
            SELECT organisation_id, :value, id, 'gtin' FROM public.products WHERE sku = :sku
            ON CONFLICT (organisation_id, value) DO NOTHING
        """), {"sku": sku, "value": barcode})

    def finish(self, result: ProductImport) -> None:
        self._connection.execute(text("""
            UPDATE public.product_imports SET
                status = :status, created_count = :created, updated_count = :updated,
                unchanged_count = :unchanged, rejected = CAST(:rejected AS jsonb),
                error = :error, finished_at = now()
            WHERE id = :id AND status = 'pending'
        """), {
            **result.model_dump(mode="json", exclude={"rejected"}),
            "rejected": json.dumps([row.model_dump() for row in result.rejected]),
        })
