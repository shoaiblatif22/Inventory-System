"""The app wires concrete repositories and services behind their interfaces."""

from unittest.mock import MagicMock

from app.__main__ import barcode_service, import_service, product_service
from app.modules.catalogue.interfaces import (
    BarcodeServiceInterface,
    BarcodeStore,
    ImportServiceInterface,
    ImportStore,
    ProductCatalogueInterface,
    ProductStore,
)
from app.modules.stock.interfaces import ProductServiceInterface, StockStore


def test_product_service_is_built_from_interfaces():
    service = product_service(MagicMock(), MagicMock())

    assert isinstance(service, ProductServiceInterface)
    assert isinstance(service._catalogue, ProductCatalogueInterface)
    assert isinstance(service._catalogue._store, ProductStore)
    assert isinstance(service._barcodes, BarcodeServiceInterface)
    assert isinstance(service._stock, StockStore)


def test_catalogue_services_are_built_from_interfaces():
    barcodes, imports = barcode_service(MagicMock()), import_service(MagicMock())

    assert isinstance(barcodes, BarcodeServiceInterface)
    assert isinstance(barcodes._store, BarcodeStore)
    assert isinstance(imports, ImportServiceInterface)
    assert isinstance(imports._store, ImportStore)
