"""Product and stock HTTP endpoints. Translates service errors into HTTP responses."""

from collections.abc import Callable
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import Response

from app.modules.catalogue.service import NewProduct, Product, ProductChanges, ScannedProduct
from app.modules.stock.service import (
    DuplicateSKUError,
    InsufficientStockError,
    ProductNotFoundError,
    ProductServiceInterface,
    ShopRequiredError,
    StockAdjustment,
    UnknownBarcodeError,
)


def create_router(get_service: Callable[..., ProductServiceInterface]) -> APIRouter:
    """Product routes, given a FastAPI dependency that provides the service per request."""
    router = APIRouter()
    Service = Annotated[ProductServiceInterface, Depends(get_service)]

    @router.post(
        "/products", status_code=status.HTTP_201_CREATED, response_model=Product,
        responses={
            403: {"description": "No shop is available for this request"},
            409: {"description": "SKU already exists in this shop"},
        },
    )
    def create_product(product: NewProduct, service: Service) -> Product:
        try:
            return service.create(product)
        except DuplicateSKUError as exc:
            raise HTTPException(status.HTTP_409_CONFLICT, "SKU already exists") from exc
        except ShopRequiredError as exc:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Shop required") from exc

    @router.get("/products")
    def list_products(
        service: Service,
        sku: Annotated[str | None, Query(description="Only the product with this exact SKU")] = None,
        archived: Annotated[bool, Query(description="List archived products instead of active ones")] = False,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> list[Product]:
        return service.list_all(sku=sku, archived=archived, limit=limit, offset=offset)

    @router.get(
        "/products/by-barcode/{barcode}", response_model=ScannedProduct, tags=["barcodes"],
        responses={404: {"description": "No product in this shop has this barcode"}},
    )
    def lookup(barcode: str, service: Service) -> ScannedProduct:
        """Scanner lookup: the product and how many units one scan of this barcode counts as."""
        try:
            return service.lookup(barcode)
        except UnknownBarcodeError as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown barcode") from exc

    @router.get("/products/{sku}")
    def get_product(sku: str, service: Service) -> Product:
        try:
            return service.get(sku)
        except ProductNotFoundError as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Product not found") from exc

    @router.patch("/products/{sku}")
    def update_product(sku: str, changes: ProductChanges, service: Service) -> Product:
        """Edit a product. Past sale lines keep the price and VAT rate they were sold at."""
        try:
            return service.update(sku, changes)
        except ProductNotFoundError as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Product not found") from exc

    @router.delete(
        "/products/{sku}", response_model=Product,
        responses={
            200: {"description": "The product has been stocked before, so it was archived"},
            204: {"description": "The product was never stocked and was deleted"},
            404: {"description": "Product not found"},
        },
    )
    def retire_product(sku: str, service: Service) -> Product | Response:
        """Archive a product that has ever been stocked, or delete it with its barcodes.

        Restore an archived product with PATCH {"archived": false}.
        """
        try:
            archived = service.retire(sku)
        except ProductNotFoundError as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Product not found") from exc
        return archived or Response(status_code=status.HTTP_204_NO_CONTENT)

    @router.post("/products/{sku}/stock", response_model=Product)
    def adjust_stock(sku: str, adjustment: StockAdjustment, service: Service) -> Product:
        try:
            return service.adjust_stock(sku, adjustment.delta)
        except ProductNotFoundError as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Product not found") from exc
        except InsufficientStockError as exc:
            raise HTTPException(422, "Stock cannot be negative") from exc

    return router
