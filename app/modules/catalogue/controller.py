"""Barcode, scanner-lookup and CSV import endpoints. Translates service errors into responses."""

from collections.abc import Callable
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Body, Depends, HTTPException, Response, status
from fastapi.responses import JSONResponse

from app.modules.catalogue.service import (
    Barcode,
    BarcodeInUseError,
    BarcodeService,
    ImportService,
    InvalidImportError,
    ProductImport,
    ScannedProduct,
    ShopRequiredError,
    UnknownBarcodeError,
    UnknownImportError,
    UnknownProductError,
)
from app.platform.idempotency import OptionalKey, idempotent_post
from app.platform.shop_session import ShopConnection

_NO_PRODUCT: dict[int | str, dict[str, Any]] = {404: {"description": "Product not found"}}
MAX_IMPORT_BYTES = 5 * 1024 * 1024
CsvFile = Annotated[bytes, Body(media_type="text/csv", description=(
    "UTF-8 CSV with a header row. Columns: sku, name, price (pounds with VAT, e.g. 1.25), "
    "and optional vat_rate (standard, reduced, zero, exempt) and barcode."
))]


def create_router(get_service: Callable[..., BarcodeService]) -> APIRouter:
    router = APIRouter(tags=["barcodes"])
    Service = Annotated[BarcodeService, Depends(get_service)]

    @router.get(
        "/products/by-barcode/{barcode}", response_model=ScannedProduct,
        responses={404: {"description": "No product in this shop has this barcode"}},
    )
    def lookup(barcode: str, service: Service) -> ScannedProduct:
        """Scanner lookup: the product and how many units one scan of this barcode counts as."""
        try:
            return service.lookup(barcode)
        except UnknownBarcodeError as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown barcode") from exc

    @router.post(
        "/products/{sku}/barcodes", status_code=status.HTTP_201_CREATED, response_model=Barcode,
        responses={**_NO_PRODUCT, 409: {"description": "Barcode already on a product in this shop"}},
    )
    def add_barcode(
        sku: str, barcode: Barcode, service: Service, connection: ShopConnection,
        key: OptionalKey,
    ) -> Barcode | JSONResponse:
        """Attach a barcode. Use `units_per_scan` above 1 for case or multipack barcodes."""
        def work() -> Barcode:
            try:
                return service.add(sku, barcode)
            except UnknownProductError as exc:
                raise HTTPException(status.HTTP_404_NOT_FOUND, "Product not found") from exc
            except BarcodeInUseError as exc:
                raise HTTPException(
                    status.HTTP_409_CONFLICT,
                    {"message": "Barcode already in use", "product_name": exc.product_name},
                ) from exc

        return idempotent_post(connection, key, status.HTTP_201_CREATED, work)

    @router.get("/products/{sku}/barcodes", responses=_NO_PRODUCT)
    def list_barcodes(sku: str, service: Service) -> list[Barcode]:
        try:
            return service.list_for(sku)
        except UnknownProductError as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Product not found") from exc

    @router.delete(
        "/products/{sku}/barcodes/{barcode}", status_code=status.HTTP_204_NO_CONTENT,
        responses={404: {"description": "Product or barcode not found"}},
    )
    def remove_barcode(sku: str, barcode: str, service: Service) -> Response:
        try:
            service.remove(sku, barcode)
        except (UnknownProductError, UnknownBarcodeError) as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Barcode not found") from exc
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    return router


def create_import_router(get_service: Callable[..., ImportService]) -> APIRouter:
    router = APIRouter(tags=["product imports"])
    Service = Annotated[ImportService, Depends(get_service)]

    @router.post(
        "/products/imports", status_code=status.HTTP_202_ACCEPTED, response_model=ProductImport,
        responses={
            403: {"description": "No shop is available for this request"},
            413: {"description": "File larger than 5 MB"},
            422: {"description": "Not UTF-8, or a required column is missing"},
        },
    )
    def start_import(
        file: CsvFile, service: Service, connection: ShopConnection, key: OptionalKey,
    ) -> ProductImport | JSONResponse:
        """Queue a CSV import and return at once. Poll GET /products/imports/{id} for the
        outcome. Existing SKUs are updated, so uploading the same file again is safe."""
        if len(file) > MAX_IMPORT_BYTES:
            raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "File larger than 5 MB")
        try:
            source = file.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise HTTPException(422, "File must be UTF-8 CSV") from exc

        def work() -> ProductImport:
            try:
                return service.start(source)
            except InvalidImportError as exc:
                raise HTTPException(422, str(exc)) from exc
            except ShopRequiredError as exc:
                raise HTTPException(status.HTTP_403_FORBIDDEN, "Shop required") from exc

        return idempotent_post(connection, key, status.HTTP_202_ACCEPTED, work)

    @router.get(
        "/products/imports/{import_id}", response_model=ProductImport,
        responses={404: {"description": "Import not found"}},
    )
    def get_import(import_id: UUID, service: Service) -> ProductImport:
        """Import status, counts, and each rejected row with its line number and reason."""
        try:
            return service.get(import_id)
        except UnknownImportError as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Import not found") from exc

    return router
