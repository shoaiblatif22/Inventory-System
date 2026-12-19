"""Product and stock HTTP endpoints. Translates service errors into HTTP responses."""

from collections.abc import Callable
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import Response

from app.modules.catalogue.models import (
    DuplicateSKUError,
    NewProduct,
    Product,
    ProductChanges,
    ScannedProduct,
    ShopRequiredError,
    UnknownBarcodeError,
)
from app.modules.catalogue.models import UnknownProductError as ProductNotFoundError
from app.modules.stock.interfaces import ProductServiceInterface
from app.modules.stock.models import (
    Delivery,
    InsufficientStockError,
    StockAdjustment,
    StockMovement,
)


def create_router(get_service: Callable[..., ProductServiceInterface]) -> APIRouter:
    """Product routes, given a FastAPI dependency that provides the service per request."""
    router = APIRouter()
    ProductServiceDep = Annotated[ProductServiceInterface, Depends(get_service)]

    @router.post(
        "/products", status_code=status.HTTP_201_CREATED, response_model=Product,
        responses={
            403: {"description": "No shop is available for this request"},
            409: {"description": "SKU already exists in this shop"},
        },
    )
    def create_product(product: NewProduct, product_service: ProductServiceDep) -> Product:
        try:
            return product_service.create(product)
        except DuplicateSKUError as exc:
            raise HTTPException(status.HTTP_409_CONFLICT, "SKU already exists") from exc
        except ShopRequiredError as exc:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Shop required") from exc

    @router.get("/products")
    def list_products(
        product_service: ProductServiceDep,
        sku: Annotated[str | None, Query(description="Only the product with this exact SKU")] = None,
        archived: Annotated[bool, Query(description="List archived products instead of active ones")] = False,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> list[Product]:
        return product_service.list_all(sku=sku, archived=archived, limit=limit, offset=offset)

    @router.get(
        "/products/by-barcode/{barcode}", response_model=ScannedProduct, tags=["barcodes"],
        responses={404: {"description": "No product in this shop has this barcode"}},
    )
    def lookup(barcode: str, product_service: ProductServiceDep) -> ScannedProduct:
        """Scanner lookup: the product and how many units one scan of this barcode counts as."""
        try:
            return product_service.lookup(barcode)
        except UnknownBarcodeError as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown barcode") from exc

    @router.get("/products/{sku}")
    def get_product(sku: str, product_service: ProductServiceDep) -> Product:
        try:
            return product_service.get(sku)
        except ProductNotFoundError as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Product not found") from exc

    @router.patch("/products/{sku}")
    def update_product(sku: str, changes: ProductChanges, product_service: ProductServiceDep) -> Product:
        """Edit a product. Past sale lines keep the price and VAT rate they were sold at."""
        try:
            return product_service.update(sku, changes)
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
    def retire_product(sku: str, product_service: ProductServiceDep) -> Product | Response:
        """Archive a product that has ever been stocked, or delete it with its barcodes.

        Restore an archived product with PATCH {"archived": false}.
        """
        try:
            archived = product_service.retire(sku)
        except ProductNotFoundError as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Product not found") from exc
        return archived or Response(status_code=status.HTTP_204_NO_CONTENT)

    @router.post(
        "/products/{sku}/stock", response_model=Product, tags=["stock"],
        responses={404: {"description": "Product not found"},
                   422: {"description": "Stock cannot go below zero"}},
    )
    def adjust_stock(sku: str, adjustment: StockAdjustment, product_service: ProductServiceDep) -> Product:
        """Adjust stock, for example to write off damaged items. The optional reason is kept
        as the movement's note."""
        try:
            return product_service.adjust_stock(sku, adjustment.delta, "adjustment", adjustment.reason)
        except ProductNotFoundError as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Product not found") from exc
        except InsufficientStockError as exc:
            raise HTTPException(422, "Stock cannot be negative") from exc

    @router.post(
        "/products/{sku}/deliveries", response_model=Product, tags=["stock"],
        responses={404: {"description": "Product not found"},
                   422: {"description": "The quantity must be a whole number above zero"}},
    )
    def record_delivery(sku: str, delivery: Delivery, product_service: ProductServiceDep) -> Product:
        """Record units received from a supplier as a receipt movement."""
        try:
            return product_service.adjust_stock(sku, delivery.quantity, "receipt")
        except ProductNotFoundError as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Product not found") from exc

    @router.get(
        "/products/{sku}/stock-history", tags=["stock"],
        responses={404: {"description": "No product in this shop has this SKU"}},
    )
    def stock_history(
        sku: str, product_service: ProductServiceDep,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> list[StockMovement]:
        """Every change to the product's stock, newest first."""
        try:
            return product_service.history(sku, limit=limit, offset=offset)
        except ProductNotFoundError as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Product not found") from exc

    return router
