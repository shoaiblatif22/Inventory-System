"""Inventory System API: loads config, wires repository -> service -> controller, serves.

Run with `python -m app`.
"""

import uvicorn
from fastapi import FastAPI

from app.config import load_settings
from app.database.db import CatalogueConnection, StockConnection
from app.health import router as health_router
from app.modules.catalogue import controller as catalogue_controller
from app.modules.catalogue.repository import (
    BarcodeRepository,
    ImportRepository,
    ProductRepository,
)
from app.modules.catalogue.service import BarcodeService, ImportService, ProductCatalogue
from app.modules.stock import controller as stock_controller
from app.modules.stock.repository import SaleRepository, StockRepository, StockTakeRepository
from app.modules.stock.service import ProductService, SaleService, StockTakeService
from app.telemetry import setup_telemetry
from ui import controller as web_controller


def barcode_service(catalogue: CatalogueConnection) -> BarcodeService:
    return BarcodeService(BarcodeRepository(catalogue))


def import_service(catalogue: CatalogueConnection) -> ImportService:
    return ImportService(ImportRepository(catalogue))


def product_service(catalogue: CatalogueConnection, stock: StockConnection) -> ProductService:
    return ProductService(
        ProductCatalogue(ProductRepository(catalogue)),
        BarcodeService(BarcodeRepository(catalogue)),
        StockRepository(stock),
    )


def stock_take_service(
    catalogue: CatalogueConnection, stock: StockConnection,
) -> StockTakeService:
    return StockTakeService(
        BarcodeService(BarcodeRepository(catalogue)),
        ProductCatalogue(ProductRepository(catalogue)),
        StockTakeRepository(stock),
        StockRepository(stock),
    )


def sale_service(catalogue: CatalogueConnection, stock: StockConnection) -> SaleService:
    return SaleService(BarcodeService(BarcodeRepository(catalogue)), SaleRepository(stock))


def create_app() -> FastAPI:
    api = FastAPI(title="Inventory System")
    api.include_router(health_router)
    api.include_router(catalogue_controller.create_import_router(import_service))
    api.include_router(catalogue_controller.create_router(barcode_service))
    api.include_router(stock_controller.create_router(product_service))
    api.include_router(stock_controller.create_stock_take_router(stock_take_service))
    api.include_router(stock_controller.create_sale_router(sale_service))
    api.include_router(web_controller.create_router(product_service, barcode_service, import_service))
    api.include_router(web_controller.create_stock_take_router(stock_take_service))
    api.include_router(web_controller.create_till_router())
    api.mount("/static", web_controller.static_files, name="static")
    return api


app = create_app()


def main() -> None:
    settings = load_settings()
    setup_telemetry(app, settings)
    # log_config=None keeps uvicorn's own logs on the root logger set up above; the request
    # log in app.telemetry replaces its access log, with trace IDs.
    uvicorn.run(
        app, host=settings.api_host, port=settings.api_port, log_config=None, access_log=False,
    )


if __name__ == "__main__":
    main()
