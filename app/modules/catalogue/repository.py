"""Catalogue database persistence within the caller's shop-scoped (RLS) transaction."""

import json
from collections.abc import Sequence
from typing import Any, override
from uuid import UUID

from sqlalchemy import Connection, text

from app.modules.catalogue.interfaces import BarcodeStore, ImportStore, ProductStore
from app.modules.catalogue.models import (
    Barcode,
    BarcodeKind,
    NewProduct,
    Product,
    ProductChanges,
    ProductImport,
    ScannedProduct,
    UpsertResult,
    VatRate,
)

_IMPORT_COLUMNS = """
    id, created_count AS created, updated_count AS updated, unchanged_count AS unchanged, rejected
"""
_PRODUCT_COLUMNS = "sku, name, price_pence, vat_rate_code, archived_at IS NOT NULL"


def _product(row: Sequence[Any]) -> Product:
    return Product(
        sku=row[0], name=row[1], price_pence=row[2], vat_rate=VatRate(row[3]), archived=row[4],
    )


def _current_shop(connection: Connection) -> UUID | None:
    shop: UUID | None = connection.execute(
        text("SELECT id FROM public.organisations")
    ).scalar_one_or_none()
    return shop


class ProductRepository(ProductStore):
    """Implements ProductStore on PostgreSQL."""

    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    @override
    def current_shop(self) -> UUID | None:
        return _current_shop(self._connection)

    @override
    def create(self, shop: UUID, product: Product) -> Product | None:
        row = self._connection.execute(text(f"""
            INSERT INTO public.products
                (organisation_id, sku, name, price_pence, vat_rate_code, archived_at)
            VALUES (:shop, :sku, :name, :price_pence, :vat_rate,
                    CASE WHEN :archived THEN now() END)
            ON CONFLICT (organisation_id, sku) DO NOTHING
            RETURNING {_PRODUCT_COLUMNS}
        """), {"shop": shop, **product.model_dump(mode="json")}).one_or_none()
        return None if row is None else _product(row)

    @override
    def list_all(
        self, *, sku: str | None = None, archived: bool | None = None,
        limit: int = 50, offset: int = 0, search: str | None = None,
    ) -> list[Product]:
        return [_product(row) for row in self._connection.execute(text(f"""
            SELECT {_PRODUCT_COLUMNS} FROM public.products
            WHERE (CAST(:sku AS text) IS NULL OR sku = :sku)
              AND (CAST(:archived AS boolean) IS NULL OR (archived_at IS NOT NULL) = :archived)
              AND (CAST(:search AS text) IS NULL
                   OR strpos(lower(sku), lower(:search)) > 0
                   OR strpos(lower(name), lower(:search)) > 0)
            ORDER BY sku LIMIT :limit OFFSET :offset
        """), {
            "sku": sku, "archived": archived, "search": search, "limit": limit, "offset": offset,
        })]

    @override
    def get(self, sku: str) -> Product | None:
        row = self._connection.execute(text(f"""
            SELECT {_PRODUCT_COLUMNS} FROM public.products WHERE sku = :sku
        """), {"sku": sku}).one_or_none()
        return None if row is None else _product(row)

    @override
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
            RETURNING {_PRODUCT_COLUMNS}
        """), {"sku": sku, **changes.model_dump(mode="json")}).one_or_none()
        return None if row is None else _product(row)

    @override
    def delete(self, sku: str) -> bool:
        row = self._connection.execute(
            text("DELETE FROM public.products WHERE sku = :sku RETURNING sku"), {"sku": sku},
        ).first()
        return row is not None


class BarcodeRepository(BarcodeStore):
    """Implements BarcodeStore on PostgreSQL."""

    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    @override
    def product_id(self, sku: str) -> UUID | None:
        product_id: UUID | None = self._connection.execute(
            text("SELECT id FROM public.products WHERE sku = :sku"), {"sku": sku},
        ).scalar_one_or_none()
        return product_id

    @override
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

    @override
    def owner_name(self, value: str) -> str | None:
        name: str | None = self._connection.execute(text("""
            SELECT p.name FROM public.product_identifiers i
            JOIN public.products p ON p.organisation_id = i.organisation_id AND p.id = i.product_id
            WHERE i.value = :value
        """), {"value": value}).scalar_one_or_none()
        return name

    @override
    def list_for(self, product_id: UUID) -> list[Barcode]:
        rows = self._connection.execute(text("""
            SELECT value, kind, units_per_scan FROM public.product_identifiers
            WHERE product_id = :product_id ORDER BY created_at, value
        """), {"product_id": product_id})
        return [Barcode(value=r[0], kind=BarcodeKind(r[1]), units_per_scan=r[2]) for r in rows]

    @override
    def remove(self, product_id: UUID, value: str) -> bool:
        row = self._connection.execute(text("""
            DELETE FROM public.product_identifiers
            WHERE product_id = :product_id AND value = :value RETURNING value
        """), {"product_id": product_id, "value": value}).first()
        return row is not None

    @override
    def lookup(self, value: str) -> ScannedProduct | None:
        """One index lookup on (organisation_id, value) and one on the product key."""
        row = self._connection.execute(text("""
            SELECT i.value, i.units_per_scan, p.sku, p.name, p.price_pence, p.vat_rate_code,
                   p.archived_at IS NOT NULL
            FROM public.product_identifiers i
            JOIN public.products p ON p.organisation_id = i.organisation_id AND p.id = i.product_id
            WHERE i.value = :value
        """), {"value": value}).one_or_none()
        if row is None:
            return None
        return ScannedProduct(barcode=row[0], units_per_scan=row[1], product=_product(row[2:]))


class ImportRepository(ImportStore):
    """Implements ImportStore on PostgreSQL."""

    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    @override
    def current_shop(self) -> UUID | None:
        return _current_shop(self._connection)

    @override
    def save(self, result: ProductImport) -> ProductImport:
        row = self._connection.execute(text(f"""
            INSERT INTO public.product_imports
                (organisation_id, created_count, updated_count, unchanged_count, rejected)
            SELECT id, :created, :updated, :unchanged, CAST(:rejected AS jsonb)
            FROM public.organisations
            RETURNING {_IMPORT_COLUMNS}
        """), {
            **result.model_dump(mode="json", exclude={"id", "rejected"}),
            "rejected": json.dumps([row.model_dump() for row in result.rejected]),
        }).mappings().one()
        return ProductImport.model_validate(dict(row))

    @override
    def get(self, import_id: UUID) -> ProductImport | None:
        row = self._connection.execute(text(f"""
            SELECT {_IMPORT_COLUMNS} FROM public.product_imports WHERE id = :id
        """), {"id": import_id}).mappings().one_or_none()
        return None if row is None else ProductImport.model_validate(dict(row))

    @override
    def barcode_owner(self, barcode: str) -> str | None:
        sku: str | None = self._connection.execute(text("""
            SELECT p.sku FROM public.product_identifiers i
            JOIN public.products p ON p.organisation_id = i.organisation_id AND p.id = i.product_id
            WHERE i.value = :value
        """), {"value": barcode}).scalar_one_or_none()
        return sku

    @override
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

    @override
    def add_barcode(self, sku: str, barcode: str) -> None:
        self._connection.execute(text("""
            INSERT INTO public.product_identifiers (organisation_id, value, product_id, kind)
            SELECT organisation_id, :value, id, 'gtin' FROM public.products WHERE sku = :sku
            ON CONFLICT (organisation_id, value) DO NOTHING
        """), {"sku": sku, "value": barcode})
