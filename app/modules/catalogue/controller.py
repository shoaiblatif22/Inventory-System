"""Barcode and scanner-lookup HTTP endpoints. Translates service errors into responses."""

from collections.abc import Callable
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.responses import JSONResponse

from app.modules.catalogue.service import (
    Barcode,
    BarcodeInUseError,
    BarcodeService,
    ScannedProduct,
    UnknownBarcodeError,
    UnknownProductError,
)
from app.platform.idempotency import OptionalKey, idempotent_post
from app.platform.shop_session import ShopConnection

_NO_PRODUCT: dict[int | str, dict[str, Any]] = {404: {"description": "Product not found"}}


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
