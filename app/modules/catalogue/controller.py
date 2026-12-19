"""Barcode and CSV import endpoints. Translates service errors into responses."""

from collections.abc import Callable
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Body, Depends, HTTPException, Response, status

from app.modules.catalogue.interfaces import BarcodeServiceInterface, ImportServiceInterface
from app.modules.catalogue.models import (
    Barcode,
    BarcodeInUseError,
    InvalidImportError,
    ProductImport,
    ShopRequiredError,
    UnknownBarcodeError,
    UnknownImportError,
    UnknownProductError,
)

_NO_PRODUCT: dict[int | str, dict[str, Any]] = {404: {"description": "Product not found"}}
MAX_IMPORT_BYTES = 5 * 1024 * 1024
CsvFile = Annotated[bytes, Body(media_type="text/csv", description=(
    "UTF-8 CSV with a header row. Columns: sku, name, price (pounds with VAT, e.g. 1.25), "
    "and optional vat_rate (standard, reduced, zero, exempt) and barcode."
))]


def create_router(get_service: Callable[..., BarcodeServiceInterface]) -> APIRouter:
    router = APIRouter(tags=["barcodes"])
    BarcodeServiceDep = Annotated[BarcodeServiceInterface, Depends(get_service)]

    @router.post(
        "/products/{sku}/barcodes", status_code=status.HTTP_201_CREATED, response_model=Barcode,
        responses={**_NO_PRODUCT, 409: {"description": "Barcode already on a product in this shop"}},
    )
    def add_barcode(sku: str, barcode: Barcode, barcode_service: BarcodeServiceDep) -> Barcode:
        """Attach a barcode. Use `units_per_scan` above 1 for case or multipack barcodes."""
        try:
            return barcode_service.add(sku, barcode)
        except UnknownProductError as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Product not found") from exc
        except BarcodeInUseError as exc:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                {"message": "Barcode already in use", "product_name": exc.product_name},
            ) from exc

    @router.get("/products/{sku}/barcodes", responses=_NO_PRODUCT)
    def list_barcodes(sku: str, barcode_service: BarcodeServiceDep) -> list[Barcode]:
        try:
            return barcode_service.list_for(sku)
        except UnknownProductError as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Product not found") from exc

    @router.delete(
        "/products/{sku}/barcodes/{barcode}", status_code=status.HTTP_204_NO_CONTENT,
        responses={404: {"description": "Product or barcode not found"}},
    )
    def remove_barcode(sku: str, barcode: str, barcode_service: BarcodeServiceDep) -> Response:
        try:
            barcode_service.remove(sku, barcode)
        except (UnknownProductError, UnknownBarcodeError) as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Barcode not found") from exc
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    return router


def create_import_router(get_service: Callable[..., ImportServiceInterface]) -> APIRouter:
    router = APIRouter(tags=["product imports"])
    ImportServiceDep = Annotated[ImportServiceInterface, Depends(get_service)]

    @router.post(
        "/products/imports", status_code=status.HTTP_201_CREATED, response_model=ProductImport,
        responses={
            403: {"description": "No shop is available for this request"},
            413: {"description": "File larger than 5 MB"},
            422: {"description": "Not UTF-8, or a required column is missing"},
        },
    )
    def run_import(file: CsvFile, import_service: ImportServiceDep) -> ProductImport:
        """Import a CSV file and return the outcome: counts, and each rejected row with its
        line number and reason. Existing SKUs are updated, so uploading the same file again
        is safe."""
        if len(file) > MAX_IMPORT_BYTES:
            raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "File larger than 5 MB")
        try:
            source = file.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise HTTPException(422, "File must be UTF-8 CSV") from exc
        try:
            return import_service.run(source)
        except InvalidImportError as exc:
            raise HTTPException(422, str(exc)) from exc
        except ShopRequiredError as exc:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Shop required") from exc

    @router.get(
        "/products/imports/{import_id}", response_model=ProductImport,
        responses={404: {"description": "Import not found"}},
    )
    def get_import(import_id: UUID, import_service: ImportServiceDep) -> ProductImport:
        """A past import's counts, and each rejected row with its line number and reason."""
        try:
            return import_service.get(import_id)
        except UnknownImportError as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Import not found") from exc

    return router
