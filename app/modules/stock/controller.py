"""Product and stock HTTP endpoints. Translates service errors into HTTP responses."""

from collections.abc import Callable
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import JSONResponse

from app.modules.catalogue.service import NewProduct, Product, ProductChanges
from app.modules.stock.service import (
    DuplicateSKUError,
    InsufficientStockError,
    ProductNotFoundError,
    ProductService,
    ShopRequiredError,
    StockAdjustment,
)
from app.platform.idempotency import OptionalKey, idempotent_post
from app.platform.shop_session import ShopConnection


def create_router(get_service: Callable[..., ProductService]) -> APIRouter:
    """Product routes, given a FastAPI dependency that provides the service per request."""
    router = APIRouter()
    Service = Annotated[ProductService, Depends(get_service)]

    @router.post(
        "/products", status_code=status.HTTP_201_CREATED, response_model=Product,
        responses={
            403: {"description": "No shop is available for this request"},
            409: {"description": "SKU already exists in this shop"},
        },
    )
    def create_product(
        product: NewProduct, service: Service, connection: ShopConnection, key: OptionalKey,
    ) -> Product | JSONResponse:
        def work() -> Product:
            try:
                return service.create(product)
            except DuplicateSKUError as exc:
                raise HTTPException(status.HTTP_409_CONFLICT, "SKU already exists") from exc
            except ShopRequiredError as exc:
                raise HTTPException(status.HTTP_403_FORBIDDEN, "Shop required") from exc

        return idempotent_post(connection, key, status.HTTP_201_CREATED, work)

    @router.get("/products")
    def list_products(
        service: Service,
        sku: Annotated[str | None, Query(description="Only the product with this exact SKU")] = None,
        archived: Annotated[bool | None, Query(description="Filter by archived status")] = None,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> list[Product]:
        return service.list_all(sku=sku, archived=archived, limit=limit, offset=offset)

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

    @router.post("/products/{sku}/stock", response_model=Product)
    def adjust_stock(
        sku: str, adjustment: StockAdjustment, service: Service,
        connection: ShopConnection, key: OptionalKey,
    ) -> Product | JSONResponse:
        def work() -> Product:
            try:
                return service.adjust_stock(sku, adjustment.delta)
            except ProductNotFoundError as exc:
                raise HTTPException(status.HTTP_404_NOT_FOUND, "Product not found") from exc
            except InsufficientStockError as exc:
                raise HTTPException(422, "Stock cannot be negative") from exc

        return idempotent_post(connection, key, status.HTTP_200_OK, work)

    return router
