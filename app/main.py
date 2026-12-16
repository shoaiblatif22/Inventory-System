"""Inventory System API."""

from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Query, status
from fastapi.responses import JSONResponse

from app.modules.catalogue.service import NewProduct, Product, ProductChanges
from app.modules.stock.service import (
    DuplicateSKUError,
    InsufficientStockError,
    PostgresProductRepository,
    ShopRequiredError,
    StockAdjustment,
)
from app.platform.health import router as health_router
from app.platform.idempotency import OptionalKey, idempotent_post
from app.platform.shop_session import ShopConnection

app = FastAPI(title="Inventory System")
app.include_router(health_router)


def get_product_repository(connection: ShopConnection) -> PostgresProductRepository:
    return PostgresProductRepository(connection)


Repository = Annotated[PostgresProductRepository, Depends(get_product_repository)]


@app.post(
    "/products", status_code=status.HTTP_201_CREATED, response_model=Product,
    responses={
        403: {"description": "No shop is available for this request"},
        409: {"description": "SKU already exists in this shop"},
    },
)
def create_product(
    product: NewProduct, repository: Repository, connection: ShopConnection, key: OptionalKey,
) -> Product | JSONResponse:
    def work() -> Product:
        try:
            return repository.create(product)
        except DuplicateSKUError as exc:
            raise HTTPException(status.HTTP_409_CONFLICT, "SKU already exists") from exc
        except ShopRequiredError as exc:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Shop required") from exc

    return idempotent_post(connection, key, status.HTTP_201_CREATED, work)


@app.get("/products")
def list_products(
    repository: Repository,
    sku: Annotated[str | None, Query(description="Only the product with this exact SKU")] = None,
    archived: Annotated[bool | None, Query(description="Filter by archived status")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[Product]:
    return repository.list_all(sku=sku, archived=archived, limit=limit, offset=offset)


@app.get("/products/{sku}")
def get_product(sku: str, repository: Repository) -> Product:
    try:
        return repository.get(sku)
    except KeyError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Product not found") from exc


@app.patch("/products/{sku}")
def update_product(sku: str, changes: ProductChanges, repository: Repository) -> Product:
    """Edit a product. Past sale lines keep the price and VAT rate they were sold at."""
    try:
        return repository.update(sku, changes)
    except KeyError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Product not found") from exc


@app.post("/products/{sku}/stock", response_model=Product)
def adjust_stock(
    sku: str, adjustment: StockAdjustment, repository: Repository,
    connection: ShopConnection, key: OptionalKey,
) -> Product | JSONResponse:
    def work() -> Product:
        try:
            return repository.adjust_stock(sku, adjustment.delta)
        except KeyError as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Product not found") from exc
        except InsufficientStockError as exc:
            raise HTTPException(422, "Stock cannot be negative") from exc

    return idempotent_post(connection, key, status.HTTP_200_OK, work)
