"""Dependency inversion: services and repositories implement abstract interfaces, and the
controllers work with any implementation of the service interface."""

import inspect

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.modules.catalogue.interfaces import (
    BarcodeServiceInterface,
    BarcodeStore,
    ImportServiceInterface,
    ImportStore,
    ProductCatalogueInterface,
    ProductStore,
)
from app.modules.catalogue.repository import (
    BarcodeRepository,
    ImportRepository,
    ProductRepository,
)
from app.modules.catalogue.service import (
    BarcodeService,
    ImportService,
    Product,
    ProductCatalogue,
)
from app.modules.stock import controller as stock_controller
from app.modules.stock.interfaces import (
    ProductServiceInterface,
    SaleServiceInterface,
    SaleStore,
    StockStore,
    StockTakeServiceInterface,
    StockTakeStore,
)
from app.modules.stock.repository import SaleRepository, StockRepository, StockTakeRepository
from app.modules.stock.service import (
    ProductNotFoundError,
    ProductService,
    SaleService,
    StockTakeService,
)

IMPLEMENTATIONS = [
    (ProductCatalogueInterface, ProductCatalogue),
    (BarcodeServiceInterface, BarcodeService),
    (ImportServiceInterface, ImportService),
    (ProductServiceInterface, ProductService),
    (ProductStore, ProductRepository),
    (BarcodeStore, BarcodeRepository),
    (ImportStore, ImportRepository),
    (StockStore, StockRepository),
    (StockTakeServiceInterface, StockTakeService),
    (StockTakeStore, StockTakeRepository),
    (SaleServiceInterface, SaleService),
    (SaleStore, SaleRepository),
]


@pytest.mark.parametrize(("interface", "implementation"), IMPLEMENTATIONS)
def test_interface_is_abstract_and_implemented(interface, implementation):
    assert inspect.isabstract(interface)
    with pytest.raises(TypeError):
        interface()
    assert issubclass(implementation, interface)
    assert not inspect.isabstract(implementation)


@pytest.mark.parametrize(("interface", "implementation"), IMPLEMENTATIONS)
def test_implementation_overrides_every_abstract_method(interface, implementation):
    for name in interface.__abstractmethods__:
        method = getattr(implementation, name)
        assert method is not getattr(interface, name)
        assert getattr(method, "__override__", False), f"{implementation.__name__}.{name}"


class OneProductService(ProductServiceInterface):
    """A stand-in that is not ProductService: the controller only knows the interface."""

    product = Product(sku="ABC-1", name="Widget", price_pence=250, quantity=3)

    def get(self, sku):
        if sku != self.product.sku:
            raise ProductNotFoundError(sku)
        return self.product

    def list_all(self, **filters):
        return [self.product]

    create = update = lookup = adjust_stock = history = retire = recount_list = None  # not used here


def test_controller_depends_only_on_the_service_interface():
    api = FastAPI()
    api.include_router(stock_controller.create_router(OneProductService))
    client = TestClient(api)

    assert client.get("/products/ABC-1").json()["quantity"] == 3
    assert client.get("/products/NOPE").status_code == 404
    assert [p["sku"] for p in client.get("/products").json()] == ["ABC-1"]
