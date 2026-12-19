"""Product and stock HTTP endpoints. Translates service errors into HTTP responses."""

from collections.abc import Callable
from datetime import date
from typing import Annotated, Any
from uuid import UUID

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
from app.modules.stock.interfaces import (
    ProductServiceInterface,
    SaleServiceInterface,
    StockTakeServiceInterface,
)
from app.modules.stock.models import (
    ArchivedProductError,
    CompleteSale,
    CompleteStockTake,
    DailySalesSummary,
    Delivery,
    EmptySaleError,
    InsufficientStockError,
    RecountItem,
    Sale,
    SaleClosedError,
    SaleCompletedError,
    SaleLine,
    SaleScan,
    ScanResult,
    StockAdjustment,
    StockMovement,
    StockTake,
    StockTakeClosedError,
    StockTakeCompletion,
    StockTakeOpenError,
    StockTakeReview,
    StockTakeScan,
    UnknownSaleError,
    UnknownSaleLineError,
    UnknownStockTakeError,
    UnpricedProductError,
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

    @router.get("/stock/recount", tags=["stock"])
    def recount_list(product_service: ProductServiceDep) -> list[RecountItem]:
        """Products whose recorded stock is below zero: sold while the record said there were
        none, so they need counting again."""
        return product_service.recount_list()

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


_NO_STOCK_TAKE: dict[int | str, dict[str, Any]] = {
    404: {"description": "No stock take with this ID in this shop"},
}
_CLOSED: dict[int | str, dict[str, Any]] = {
    409: {"description": "The stock take is already completed or cancelled"},
}


def create_stock_take_router(
    get_service: Callable[..., StockTakeServiceInterface],
) -> APIRouter:
    """Stock take routes, given a FastAPI dependency that provides the service per request."""
    router = APIRouter(prefix="/stock-takes", tags=["stock takes"])
    StockTakeServiceDep = Annotated[StockTakeServiceInterface, Depends(get_service)]

    def not_found(exc: Exception) -> HTTPException:
        return HTTPException(status.HTTP_404_NOT_FOUND, "Stock take not found")

    def closed(exc: Exception) -> HTTPException:
        return HTTPException(status.HTTP_409_CONFLICT, "Stock take is no longer open")

    @router.post(
        "", status_code=status.HTTP_201_CREATED, response_model=StockTake,
        responses={
            403: {"description": "No shop is available for this request"},
            409: {"description": "A stock take is already open; `detail.open_stock_take_id`"},
        },
    )
    def start_stock_take(stock_take_service: StockTakeServiceDep) -> StockTake:
        """Start a stock take. Scans are grouped in it and nothing changes stock until it
        is completed. A shop can have one open stock take at a time."""
        try:
            return stock_take_service.start()
        except ShopRequiredError as exc:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Shop required") from exc
        except StockTakeOpenError as exc:
            raise HTTPException(status.HTTP_409_CONFLICT, {
                "message": "A stock take is already open",
                "open_stock_take_id": str(exc.open_id),
            }) from exc

    @router.get("/{stock_take_id}", responses=_NO_STOCK_TAKE)
    def get_stock_take(stock_take_id: UUID, stock_take_service: StockTakeServiceDep) -> StockTake:
        """The stock take with each product's count so far."""
        try:
            return stock_take_service.get(stock_take_id)
        except UnknownStockTakeError as exc:
            raise not_found(exc) from exc

    @router.post("/{stock_take_id}/cancel", responses={**_NO_STOCK_TAKE, **_CLOSED})
    def cancel_stock_take(
        stock_take_id: UUID, stock_take_service: StockTakeServiceDep,
    ) -> StockTake:
        """Cancel an open stock take. Its counts are kept for reference; stock doesn't change."""
        try:
            return stock_take_service.cancel(stock_take_id)
        except UnknownStockTakeError as exc:
            raise not_found(exc) from exc
        except StockTakeClosedError as exc:
            raise closed(exc) from exc

    @router.get("/{stock_take_id}/review", responses=_NO_STOCK_TAKE)
    def review_stock_take(
        stock_take_id: UUID, stock_take_service: StockTakeServiceDep,
    ) -> StockTakeReview:
        """Counted against recorded stock for each counted product, and the active products
        not counted yet, to recheck big differences before completing."""
        try:
            return stock_take_service.review(stock_take_id)
        except UnknownStockTakeError as exc:
            raise not_found(exc) from exc

    @router.post(
        "/{stock_take_id}/complete",
        responses={**_NO_STOCK_TAKE,
                   409: {"description": "The stock take was cancelled"}},
    )
    def complete_stock_take(
        stock_take_id: UUID, stock_take_service: StockTakeServiceDep,
        options: CompleteStockTake | None = None,
    ) -> StockTakeCompletion:
        """Complete the stock take. Each counted product is set to its count plus any sales,
        deliveries or adjustments made since it was last scanned, so the till can stay open.
        Unscanned products are left alone, or set to zero with `{"full_count": true}`.
        One `count` movement is written per product that changes. Completing again returns
        the same result and writes nothing."""
        full_count = options.full_count if options else False
        try:
            return stock_take_service.complete(stock_take_id, full_count=full_count)
        except UnknownStockTakeError as exc:
            raise not_found(exc) from exc
        except StockTakeClosedError as exc:
            raise closed(exc) from exc

    @router.post(
        "/{stock_take_id}/scans",
        responses={
            404: {"description": "Unknown stock take, or no product in this shop has the "
                                 "barcode (`Unknown barcode`)"},
            **_CLOSED,
        },
    )
    def scan_into_stock_take(
        stock_take_id: UUID, scan: StockTakeScan, stock_take_service: StockTakeServiceDep,
    ) -> ScanResult:
        """Add one scan to the product's count: the barcode's `units_per_scan` units.

        Resending the same `scan_id` (a retry) counts once and returns the original result.
        """
        try:
            return stock_take_service.scan(stock_take_id, scan)
        except UnknownBarcodeError as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown barcode") from exc
        except UnknownStockTakeError as exc:
            raise not_found(exc) from exc
        except StockTakeClosedError as exc:
            raise closed(exc) from exc

    return router


_NO_SALE: dict[int | str, dict[str, Any]] = {404: {"description": "No sale with this ID in this shop"}}


def create_sale_router(get_service: Callable[..., SaleServiceInterface]) -> APIRouter:
    """Till sale routes, given a FastAPI dependency that provides the service per request."""
    router = APIRouter(prefix="/sales", tags=["till"])
    SaleServiceDep = Annotated[SaleServiceInterface, Depends(get_service)]

    @router.post(
        "", status_code=status.HTTP_201_CREATED, response_model=Sale,
        responses={403: {"description": "No shop is available for this request"}},
    )
    def open_sale(sale_service: SaleServiceDep) -> Sale:
        """Open a new sale: the basket that scanned items are added to."""
        try:
            return sale_service.open()
        except ShopRequiredError as exc:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Shop required") from exc

    @router.get("/summary")  # before /{sale_id}, so "summary" isn't read as a sale ID
    def daily_summary(
        sale_service: SaleServiceDep,
        business_date: Annotated[date, Query(alias="date", description="Business day, e.g. 2026-03-29")],
    ) -> DailySalesSummary:
        """Takings for one business day, midnight to midnight UK time (Europe/London), so a
        day when the clocks change is 23 or 25 hours long. Gross, VAT and net per VAT rate,
        and sales and gross per payment method. Only completed sales count, without removed
        lines; VAT is rounded to the penny on each line, then added up."""
        return sale_service.daily_summary(business_date)

    @router.get("/{sale_id}", responses=_NO_SALE)
    def get_sale(sale_id: UUID, sale_service: SaleServiceDep) -> Sale:
        try:
            return sale_service.get(sale_id)
        except UnknownSaleError as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Sale not found") from exc

    @router.post(
        "/{sale_id}/scans",
        responses={
            404: {"description": "Unknown sale, or `Unknown barcode`"},
            409: {"description": "The product is archived or has no price, or the sale is "
                                 "no longer open"},
        },
    )
    def scan_into_sale(sale_id: UUID, scan: SaleScan, sale_service: SaleServiceDep) -> SaleLine:
        """Add a line for one scan: the barcode's `units_per_scan` units at the product's
        current price and VAT rate. Stock changes only when the sale completes.

        Resending the same `scan_id` (a retry) adds one line and returns the original line.
        """
        try:
            return sale_service.scan(sale_id, scan)
        except UnknownBarcodeError as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown barcode") from exc
        except UnknownSaleError as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Sale not found") from exc
        except ArchivedProductError as exc:
            raise HTTPException(status.HTTP_409_CONFLICT,
                                "This product is archived and can't be sold") from exc
        except UnpricedProductError as exc:
            raise HTTPException(status.HTTP_409_CONFLICT,
                                "This product has no price, so it can't be sold") from exc
        except SaleClosedError as exc:
            raise HTTPException(status.HTTP_409_CONFLICT, "Sale is no longer open") from exc

    @router.post(
        "/{sale_id}/complete",
        responses={**_NO_SALE,
                   409: {"description": "The sale was cancelled, or has no lines"}},
    )
    def complete_sale(sale_id: UUID, body: CompleteSale, sale_service: SaleServiceDep) -> Sale:
        """Complete the sale, paid by cash, card or other. Each line takes its units out of
        stock in the same transaction (stock may go below zero; see `GET /stock/recount`).
        The response includes totals by VAT rate. Completing again returns the same sale and
        writes nothing."""
        try:
            return sale_service.complete(sale_id, body.payment_method)
        except UnknownSaleError as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Sale not found") from exc
        except SaleClosedError as exc:
            raise HTTPException(status.HTTP_409_CONFLICT, "Sale was cancelled") from exc
        except EmptySaleError as exc:
            raise HTTPException(status.HTTP_409_CONFLICT, "Sale has no items") from exc

    @router.delete(
        "/{sale_id}/lines/{line_id}",
        responses={404: {"description": "Unknown sale, or the sale has no such line"},
                   409: {"description": "The sale is no longer open"}},
    )
    def remove_line(sale_id: UUID, line_id: UUID, sale_service: SaleServiceDep) -> Sale:
        """Remove a mis-scanned line. Returns the sale without it, so the till can show the new
        total. Stock is untouched: it only changes when a sale completes. Removing the same
        line again returns the same sale."""
        try:
            return sale_service.remove_line(sale_id, line_id)
        except UnknownSaleError as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Sale not found") from exc
        except UnknownSaleLineError as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Line not found") from exc
        except SaleClosedError as exc:
            raise HTTPException(status.HTTP_409_CONFLICT, "Sale is no longer open") from exc

    @router.post(
        "/{sale_id}/cancel",
        responses={**_NO_SALE, 409: {"description": "The sale was completed"}},
    )
    def cancel_sale(sale_id: UUID, sale_service: SaleServiceDep) -> Sale:
        """Cancel an open sale. Stock is untouched: it only changes when a sale completes.
        Cancelling again returns the same sale."""
        try:
            return sale_service.cancel(sale_id)
        except UnknownSaleError as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Sale not found") from exc
        except SaleCompletedError as exc:
            raise HTTPException(status.HTTP_409_CONFLICT, "Sale was completed") from exc

    return router
