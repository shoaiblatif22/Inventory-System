"""Back office pages: products, product detail with barcodes, CSV import, stock take and till.

Every page is plain HTML forms and links, so it works without JavaScript. HTMX (hx-boost)
swaps pages in place and runs the live search and import progress. Posts redirect back to a
page with a short message, so a refresh never repeats an action.
"""

from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Any, Literal
from urllib.parse import urlencode
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile, status
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import ValidationError

from app.modules.catalogue.interfaces import BarcodeServiceInterface, ImportServiceInterface
from app.modules.catalogue.models import (
    BarcodeInUseError,
    InvalidImportError,
    ProductChanges,
    ShopRequiredError,
    UnknownBarcodeError,
    UnknownImportError,
    UnknownProductError,
    VatRate,
)
from app.modules.catalogue.models import UnknownProductError as ProductNotFoundError
from app.modules.stock.interfaces import ProductServiceInterface, StockTakeServiceInterface
from app.modules.stock.models import (
    StockTakeClosedError,
    StockTakeOpenError,
    UnknownStockTakeError,
)
from ui.forms import BarcodeForm, ProductForm, StockForm, field_errors

HERE = Path(__file__).parent
MAX_IMPORT_BYTES = 5 * 1024 * 1024
LOW_STOCK = 10
VAT_LABELS = {
    VatRate.STANDARD: "Standard (20%)",
    VatRate.REDUCED: "Reduced (5%)",
    VatRate.ZERO: "Zero (0%)",
    VatRate.EXEMPT: "Exempt",
}

templates = Jinja2Templates(directory=HERE / "templates")
templates.env.filters["gbp"] = lambda pence: "" if pence is None else f"£{pence / 100:,.2f}"
templates.env.globals.update(LOW_STOCK=LOW_STOCK, VAT_LABELS=VAT_LABELS)

static_files = StaticFiles(directory=HERE / "static")

Filter = Literal["active", "archived", "all"]
ReturnTo = Literal["list", "detail"]


def _redirect(path: str, message: str = "", **params: str) -> RedirectResponse:
    query = urlencode({key: value for key, value in {**params, "message": message}.items() if value})
    return RedirectResponse(f"{path}?{query}" if query else path, status.HTTP_303_SEE_OTHER)


def _product_path(sku: str) -> str:
    return f"/back-office/products/{sku}"


def create_router(
    get_products: Callable[..., ProductServiceInterface],
    get_barcodes: Callable[..., BarcodeServiceInterface],
    get_imports: Callable[..., ImportServiceInterface],
) -> APIRouter:
    """Page routes, given FastAPI dependencies that provide each service per request."""
    router = APIRouter(include_in_schema=False)
    ProductServiceDep = Annotated[ProductServiceInterface, Depends(get_products)]
    BarcodeServiceDep = Annotated[BarcodeServiceInterface, Depends(get_barcodes)]
    ImportServiceDep = Annotated[ImportServiceInterface, Depends(get_imports)]

    def page(
        request: Request, name: str, code: int = status.HTTP_200_OK, **context: Any,
    ) -> HTMLResponse:
        context.setdefault("message", request.query_params.get("message", ""))
        return templates.TemplateResponse(request, name, context, status_code=code)

    def product_page(
        request: Request, sku: str, product_service: ProductServiceInterface, barcode_service: BarcodeServiceInterface,
        code: int = status.HTTP_200_OK, **context: Any,
    ) -> HTMLResponse:
        try:
            product = product_service.get(sku)
        except ProductNotFoundError:
            return page(request, "not_found.html", status.HTTP_404_NOT_FOUND, what="product")
        return page(
            request, "product.html", code,
            product=product, barcodes=barcode_service.list_for(sku), **context,
        )

    @router.get("/")
    def home() -> RedirectResponse:
        return RedirectResponse("/back-office/products", status.HTTP_303_SEE_OTHER)

    @router.get("/back-office/products")
    def products_page(
        request: Request, product_service: ProductServiceDep,
        q: Annotated[str, Query(max_length=100)] = "",
        show: Filter = "active",
        add: str = "",
    ) -> HTMLResponse:
        archived = {"active": False, "archived": True, "all": None}[show]
        rows = product_service.list_all(archived=archived, search=q.strip(), limit=200)
        return page(request, "products.html", rows=rows, q=q, show=show, adding=add)

    @router.get("/back-office/products/{sku}")
    def product_detail(
        request: Request, sku: str, product_service: ProductServiceDep, barcode_service: BarcodeServiceDep,
    ) -> HTMLResponse:
        return product_page(request, sku, product_service, barcode_service)

    @router.post("/back-office/products/{sku}")
    def save_product(
        request: Request, sku: str, product_service: ProductServiceDep, barcode_service: BarcodeServiceDep,
        name: Annotated[str, Form()] = "",
        price: Annotated[str, Form()] = "",
        vat_rate: Annotated[str, Form()] = "",
    ) -> Response:
        try:
            changes = ProductForm.model_validate(
                {"name": name, "price": price, "vat_rate": vat_rate},
            ).changes()
        except ValidationError as error:
            return product_page(
                request, sku, product_service, barcode_service, status.HTTP_422_UNPROCESSABLE_CONTENT,
                errors=field_errors(error), form={"name": name, "price": price, "vat_rate": vat_rate},
            )
        try:
            product_service.update(sku, changes)
        except ProductNotFoundError:
            return page(request, "not_found.html", status.HTTP_404_NOT_FOUND, what="product")
        return _redirect(_product_path(sku), "Changes saved.")

    @router.post("/back-office/products/{sku}/stock")
    def add_stock(
        request: Request, sku: str, product_service: ProductServiceDep, barcode_service: BarcodeServiceDep,
        quantity: Annotated[str, Form()] = "",
        return_to: Annotated[ReturnTo, Form()] = "list",
    ) -> Response:
        try:
            units = StockForm.model_validate({"quantity": quantity}).quantity
        except ValidationError as error:
            if return_to == "detail":
                return product_page(
                    request, sku, product_service, barcode_service, status.HTTP_422_UNPROCESSABLE_CONTENT,
                    errors=field_errors(error),
                )
            return _redirect("/back-office/products", field_errors(error)["quantity"], add=sku)
        try:
            product = product_service.adjust_stock(sku, units, "receipt")
        except ProductNotFoundError:
            return page(request, "not_found.html", status.HTTP_404_NOT_FOUND, what="product")
        message = f"Added {units} to {product.name}. Stock is now {product.quantity}."
        if return_to == "detail":
            return _redirect(_product_path(sku), message)
        return _redirect("/back-office/products", message)

    @router.post("/back-office/products/{sku}/archive")
    def archive_product(
        request: Request, sku: str, product_service: ProductServiceDep,
        archived: Annotated[bool, Form()],
        return_to: Annotated[ReturnTo, Form()] = "list",
    ) -> Response:
        """Archive or restore. Archiving always keeps the product, so it can be restored."""
        try:
            product = product_service.update(sku, ProductChanges(archived=archived))
        except ProductNotFoundError:
            return page(request, "not_found.html", status.HTTP_404_NOT_FOUND, what="product")
        message = f"{product.name} {'archived' if archived else 'restored'}."
        if return_to == "detail":
            return _redirect(_product_path(sku), message)
        return _redirect("/back-office/products", message, show="archived" if not archived else "")

    @router.post("/back-office/products/{sku}/barcodes")
    def add_barcode(
        request: Request, sku: str, product_service: ProductServiceDep, barcode_service: BarcodeServiceDep,
        value: Annotated[str, Form()] = "",
    ) -> Response:
        try:
            barcode = BarcodeForm.model_validate({"value": value}).barcode()
            barcode_service.add(sku, barcode)
        except ValidationError as error:
            errors = field_errors(error)
        except BarcodeInUseError as error:
            errors = {"value": f"That barcode is already on {error.product_name}."}
        except UnknownProductError:
            return page(request, "not_found.html", status.HTTP_404_NOT_FOUND, what="product")
        else:
            return _redirect(_product_path(sku), f"Barcode {barcode.value} added.")
        return product_page(
            request, sku, product_service, barcode_service, status.HTTP_422_UNPROCESSABLE_CONTENT,
            errors=errors, barcode_value=value,
        )

    @router.post("/back-office/products/{sku}/barcodes/{value}/remove")
    def remove_barcode(request: Request, sku: str, value: str, barcode_service: BarcodeServiceDep) -> Response:
        try:
            barcode_service.remove(sku, value)
        except (UnknownProductError, UnknownBarcodeError):
            return page(request, "not_found.html", status.HTTP_404_NOT_FOUND, what="barcode")
        return _redirect(_product_path(sku), f"Barcode {value} removed.")

    @router.get("/back-office/imports/new")
    def new_import(request: Request) -> HTMLResponse:
        return page(request, "import_new.html")

    @router.post("/back-office/imports")
    def start_import(
        request: Request, import_service: ImportServiceDep, file: Annotated[UploadFile, File()],
    ) -> Response:
        data = file.file.read(MAX_IMPORT_BYTES + 1)
        error = ""
        if not data:
            error = "Choose a CSV file to import."
        elif len(data) > MAX_IMPORT_BYTES:
            error = "That file is larger than 5 MB."
        else:
            try:
                finished = import_service.run(data.decode("utf-8-sig"))
            except UnicodeDecodeError:
                error = "That file isn't UTF-8 text. Save it as CSV UTF-8 and try again."
            except InvalidImportError as exc:
                error = f"{exc}. The header row needs sku, name and price."
            except ShopRequiredError:
                error = "No shop is selected, so there is nowhere to import to."
            else:
                return _redirect(f"/back-office/imports/{finished.id}")
        return page(request, "import_new.html", status.HTTP_422_UNPROCESSABLE_CONTENT, error=error)

    @router.get("/back-office/imports/{import_id}")
    def import_result(request: Request, import_id: UUID, import_service: ImportServiceDep) -> HTMLResponse:
        try:
            result = import_service.get(import_id)
        except UnknownImportError:
            return page(request, "not_found.html", status.HTTP_404_NOT_FOUND, what="import")
        return page(request, "import_result.html", result=result)

    return router


def create_stock_take_router(
    get_stock_takes: Callable[..., StockTakeServiceInterface],
) -> APIRouter:
    """Stock take pages: start or resume, the scanning screen, review, complete and cancel.
    The scanning screen sends scans straight to the JSON API from ui/static/stock-take.js."""
    router = APIRouter(include_in_schema=False, prefix="/back-office/stock-takes")
    StockTakeServiceDep = Annotated[StockTakeServiceInterface, Depends(get_stock_takes)]

    def page(
        request: Request, name: str, code: int = status.HTTP_200_OK, **context: Any,
    ) -> HTMLResponse:
        context.setdefault("message", request.query_params.get("message", ""))
        context.setdefault("section", "stock-take")
        return templates.TemplateResponse(request, name, context, status_code=code)

    def missing(request: Request) -> HTMLResponse:
        return page(request, "not_found.html", status.HTTP_404_NOT_FOUND, what="stock take")

    @router.get("")
    def stock_takes_page(request: Request) -> HTMLResponse:
        return page(request, "stock_takes.html")

    @router.post("")
    def start_stock_take(stock_take_service: StockTakeServiceDep) -> RedirectResponse:
        """Start a stock take, or resume the open one."""
        try:
            stock_take_id = stock_take_service.start().id
        except StockTakeOpenError as open_one:
            stock_take_id = open_one.open_id
        return _redirect(f"/back-office/stock-takes/{stock_take_id}")

    @router.get("/{stock_take_id}")
    def scan_screen(
        request: Request, stock_take_id: UUID, stock_take_service: StockTakeServiceDep,
    ) -> HTMLResponse:
        try:
            stock_take = stock_take_service.get(stock_take_id)
        except UnknownStockTakeError:
            return missing(request)
        return page(request, "stock_take.html", stock_take=stock_take)

    @router.get("/{stock_take_id}/review")
    def review_page(
        request: Request, stock_take_id: UUID, stock_take_service: StockTakeServiceDep,
    ) -> HTMLResponse:
        try:
            review = stock_take_service.review(stock_take_id)
        except UnknownStockTakeError:
            return missing(request)
        return page(request, "stock_take_review.html", review=review, completion=None)

    @router.post("/{stock_take_id}/complete")
    def complete(
        request: Request, stock_take_id: UUID, stock_take_service: StockTakeServiceDep,
        full_count: Annotated[bool, Form()] = False,
    ) -> Response:
        try:
            completion = stock_take_service.complete(stock_take_id, full_count=full_count)
        except UnknownStockTakeError:
            return missing(request)
        except StockTakeClosedError:
            return _redirect(f"/back-office/stock-takes/{stock_take_id}/review",
                             "This stock take was cancelled, so it can't be completed.")
        return page(request, "stock_take_review.html", review=None, completion=completion,
                    message="Stock take completed. Stock now matches the counts.")

    @router.post("/{stock_take_id}/cancel")
    def cancel(
        request: Request, stock_take_id: UUID, stock_take_service: StockTakeServiceDep,
    ) -> Response:
        try:
            stock_take_service.cancel(stock_take_id)
        except UnknownStockTakeError:
            return missing(request)
        except StockTakeClosedError:
            return _redirect("/back-office/stock-takes", "That stock take was already closed.")
        return _redirect("/back-office/stock-takes",
                         "Stock take cancelled. Its counts are kept; stock didn't change.")

    return router


def create_till_router() -> APIRouter:
    """The till screen. ui/static/till.js does the work against the JSON sale API."""
    router = APIRouter(include_in_schema=False)

    @router.get("/back-office/till")
    def till_page(request: Request) -> HTMLResponse:
        return templates.TemplateResponse(request, "till.html", {"section": "till"})

    return router
