"""Inventory System API: loads config, wires repository -> service -> controller, serves.

Run with `python -m app`.
"""

import uvicorn
from fastapi import FastAPI

from app.config import load_settings
from app.modules.catalogue import controller as catalogue_controller
from app.modules.catalogue.repository import BarcodeRepository, ImportRepository
from app.modules.catalogue.service import BarcodeService, ImportService
from app.modules.stock import controller as stock_controller
from app.modules.stock.repository import ProductRepository
from app.modules.stock.service import ProductService
from app.platform.controller import router as platform_router
from app.platform.observability import configure_logging, correlation_middleware
from app.platform.shop_session import ShopConnection
from app.web import controller as web_controller


def product_service(connection: ShopConnection) -> ProductService:
    return ProductService(ProductRepository(connection))


def barcode_service(connection: ShopConnection) -> BarcodeService:
    return BarcodeService(BarcodeRepository(connection))


def import_service(connection: ShopConnection) -> ImportService:
    return ImportService(ImportRepository(connection))


def create_app() -> FastAPI:
    api = FastAPI(title="Inventory System")
    api.middleware("http")(correlation_middleware)
    api.include_router(platform_router)
    api.include_router(catalogue_controller.create_import_router(import_service))
    api.include_router(catalogue_controller.create_router(barcode_service))
    api.include_router(stock_controller.create_router(product_service))
    api.include_router(web_controller.create_router(product_service, barcode_service, import_service))
    api.mount("/static", web_controller.static_files, name="static")
    return api


app = create_app()


def main() -> None:
    settings = load_settings()
    configure_logging()
    uvicorn.run(app, host=settings.api_host, port=settings.api_port, log_config=None)


if __name__ == "__main__":
    main()
