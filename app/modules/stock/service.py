"""Product and stock business rules. Product details come from the catalogue module, and
quantities from the stock database. This module is the only writer of stock: other features
change it through ProductServiceInterface.adjust_stock."""

from datetime import date
from typing import override
from uuid import UUID

from app.modules.catalogue.service import (
    BarcodeServiceInterface,
    DuplicateSKUError,
    NewProduct,
    Product,
    ProductCatalogueInterface,
    ProductChanges,
    ScannedProduct,
    ShopRequiredError,
    UnknownBarcodeError,
)
from app.modules.catalogue.service import UnknownProductError as ProductNotFoundError
from app.modules.stock.interfaces import (
    ProductServiceInterface,
    SaleServiceInterface,
    SaleStore,
    StockStore,
    StockTakeServiceInterface,
    StockTakeStore,
)
from app.modules.stock.models import (
    SHOP_TIME_ZONE,
    ArchivedProductError,
    CountedLine,
    DailySalesSummary,
    Delivery,
    EmptySaleError,
    InsufficientStockError,
    MovementKind,
    NewSaleLine,
    PaymentMethod,
    PaymentTotal,
    RecountItem,
    Sale,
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
    UncountedLine,
    UnknownSaleError,
    UnknownStockTakeError,
    UnpricedProductError,
    vat_totals,
)

__all__ = [
    "Delivery",
    "DuplicateSKUError",
    "EmptySaleError",
    "InsufficientStockError",
    "MovementKind",
    "ProductNotFoundError",
    "ProductService",
    "ProductServiceInterface",
    "SaleService",
    "SaleServiceInterface",
    "SaleStore",
    "ShopRequiredError",
    "StockAdjustment",
    "StockMovement",
    "StockStore",
    "StockTakeService",
    "StockTakeServiceInterface",
    "StockTakeStore",
    "UnknownBarcodeError",
]


class ProductService(ProductServiceInterface):
    """Implements ProductServiceInterface. Writes go to one database at a time: catalogue first."""

    def __init__(
        self,
        catalogue: ProductCatalogueInterface,
        barcodes: BarcodeServiceInterface,
        stock: StockStore,
    ) -> None:
        self._catalogue = catalogue
        self._barcodes = barcodes
        self._stock = stock

    def _with_stock(self, products: list[Product]) -> list[Product]:
        quantities = self._stock.quantities([product.sku for product in products])
        return [product.model_copy(update={"quantity": quantities.get(product.sku, 0)})
                for product in products]

    @override
    def create(self, product: NewProduct | Product) -> Product:
        created = self._catalogue.create(product)
        if product.quantity:
            self._stock.adjust(product.sku, product.quantity, "adjustment")
        return created.model_copy(update={"quantity": product.quantity})

    @override
    def list_all(
        self, *, sku: str | None = None, archived: bool | None = None,
        limit: int = 50, offset: int = 0, search: str | None = None,
    ) -> list[Product]:
        return self._with_stock(self._catalogue.list_all(
            sku=sku, archived=archived, limit=limit, offset=offset, search=search,
        ))

    @override
    def get(self, sku: str) -> Product:
        return self._with_stock([self._catalogue.get(sku)])[0]

    @override
    def update(self, sku: str, changes: ProductChanges) -> Product:
        return self._with_stock([self._catalogue.update(sku, changes)])[0]

    @override
    def lookup(self, barcode: str) -> ScannedProduct:
        """Scanner lookup: the product, its stock and how many units one scan counts as."""
        scanned = self._barcodes.lookup(barcode)
        return scanned.model_copy(update={"product": self._with_stock([scanned.product])[0]})

    @override
    def adjust_stock(
        self, sku: str, delta: int, kind: MovementKind = "adjustment", note: str | None = None,
    ) -> Product:
        """Stock can't go below zero; the store applies the change and its movement atomically."""
        product = self._catalogue.get(sku)
        quantity = self._stock.adjust(sku, delta, kind, note)
        if quantity is None:
            raise InsufficientStockError(sku)
        return product.model_copy(update={"quantity": quantity})

    @override
    def history(self, sku: str, *, limit: int = 50, offset: int = 0) -> list[StockMovement]:
        self._catalogue.get(sku)  # 404 for a product this shop doesn't have
        return self._stock.movements(sku, limit=limit, offset=offset)

    @override
    def recount_list(self) -> list[RecountItem]:
        below = self._stock.below_zero()
        names = {p.sku: p.name for sku in below for p in self._catalogue.list_all(sku=sku)}
        return [RecountItem(sku=sku, name=names.get(sku), quantity=quantity)
                for sku, quantity in below.items()]

    @override
    def retire(self, sku: str) -> Product | None:
        """Archive a product that has ever been stocked, otherwise delete it.

        Returns the archived product, or None when it was deleted.
        """
        if self._stock.has_record(sku):
            return self.update(sku, ProductChanges(archived=True))
        self._catalogue.delete(sku)
        return None


class StockTakeService(StockTakeServiceInterface):
    """Implements StockTakeServiceInterface. Barcodes are resolved in the catalogue first,
    then the count is written to the stock database."""

    def __init__(
        self,
        barcodes: BarcodeServiceInterface,
        catalogue: ProductCatalogueInterface,
        stock_takes: StockTakeStore,
        stock: StockStore,
    ) -> None:
        self._barcodes = barcodes
        self._catalogue = catalogue
        self._stock_takes = stock_takes
        self._stock = stock

    @override
    def start(self) -> StockTake:
        if not self._stock_takes.has_shop():
            raise ShopRequiredError
        started = self._stock_takes.start()
        if isinstance(started, UUID):
            raise StockTakeOpenError(started)
        return started

    @override
    def get(self, stock_take_id: UUID) -> StockTake:
        stock_take = self._stock_takes.get(stock_take_id)
        if stock_take is None:
            raise UnknownStockTakeError(stock_take_id)
        return stock_take

    @override
    def cancel(self, stock_take_id: UUID) -> StockTake:
        cancelled = self._stock_takes.cancel(stock_take_id)
        if cancelled is None:
            self.get(stock_take_id)  # 404 if it doesn't exist
            raise StockTakeClosedError(stock_take_id)
        return cancelled

    @override
    def scan(self, stock_take_id: UUID, scan: StockTakeScan) -> ScanResult:
        scanned = self._barcodes.lookup(scan.barcode)
        result = self._stock_takes.scan(
            stock_take_id, scan.scan_id, scanned.product.sku, scanned.units_per_scan,
        )
        if result is None:
            raise UnknownStockTakeError(stock_take_id)
        return result

    @override
    def review(self, stock_take_id: UUID) -> StockTakeReview:
        stock_take = self.get(stock_take_id)
        names = {product.sku: product.name for product in self._active_products()}
        counted = {count.sku: count.counted for count in stock_take.counts}
        recorded = self._stock.quantities(sorted(names.keys() | counted.keys()))
        return StockTakeReview(
            stock_take=stock_take,
            counted=[
                CountedLine(
                    sku=sku, name=names.get(sku), counted=quantity,
                    recorded=recorded.get(sku, 0), difference=quantity - recorded.get(sku, 0),
                )
                for sku, quantity in sorted(counted.items())
            ],
            not_counted=[
                UncountedLine(sku=sku, name=name, recorded=recorded.get(sku, 0))
                for sku, name in sorted(names.items()) if sku not in counted
            ],
        )

    def _active_products(self) -> list[Product]:
        products: list[Product] = []
        while page := self._catalogue.list_all(archived=False, limit=200, offset=len(products)):
            products.extend(page)
        return products

    @override
    def complete(self, stock_take_id: UUID, *, full_count: bool = False) -> StockTakeCompletion:
        completion = self._stock_takes.complete(stock_take_id, full_count=full_count)
        if completion is None:
            raise UnknownStockTakeError(stock_take_id)
        return completion


class SaleService(SaleServiceInterface):
    """Implements SaleServiceInterface."""

    def __init__(self, barcodes: BarcodeServiceInterface, sales: SaleStore) -> None:
        self._barcodes = barcodes
        self._sales = sales

    @override
    def open(self) -> Sale:
        if not self._sales.has_shop():
            raise ShopRequiredError
        return self._sales.open()

    @override
    def get(self, sale_id: UUID) -> Sale:
        sale = self._sales.get(sale_id)
        if sale is None:
            raise UnknownSaleError(sale_id)
        return sale

    @override
    def scan(self, sale_id: UUID, scan: SaleScan) -> SaleLine:
        product = self._barcodes.lookup(scan.barcode)
        if product.product.archived:
            raise ArchivedProductError(product.product.sku)
        if product.product.price_pence is None:
            raise UnpricedProductError(product.product.sku)
        line = self._sales.add_line(sale_id, NewSaleLine(
            scan_id=scan.scan_id, sku=product.product.sku, name=product.product.name,
            units=product.units_per_scan, unit_price_pence=product.product.price_pence,
            vat_rate=product.product.vat_rate,
        ))
        if line is None:
            raise UnknownSaleError(sale_id)
        return line

    @override
    def complete(self, sale_id: UUID, payment_method: PaymentMethod) -> Sale:
        return self._found(sale_id, self._sales.complete(sale_id, payment_method))

    @override
    def remove_line(self, sale_id: UUID, line_id: UUID) -> Sale:
        return self._found(sale_id, self._sales.remove_line(sale_id, line_id))

    @override
    def cancel(self, sale_id: UUID) -> Sale:
        return self._found(sale_id, self._sales.cancel(sale_id))

    @override
    def daily_summary(self, business_date: date) -> DailySalesSummary:
        lines = self._sales.sold_lines(business_date, SHOP_TIME_ZONE)
        by_rate = vat_totals((line.vat_rate, line.line_total_pence) for line in lines)
        payments: dict[PaymentMethod, tuple[set[UUID], int]] = {}
        for line in lines:
            sales, gross = payments.get(line.payment_method, (set(), 0))
            payments[line.payment_method] = (sales | {line.sale_id}, gross + line.line_total_pence)
        gross = sum(rate.gross_pence for rate in by_rate)
        vat = sum(rate.vat_pence for rate in by_rate)
        return DailySalesSummary(
            business_date=business_date, time_zone=SHOP_TIME_ZONE,
            sales=len({line.sale_id for line in lines}),
            gross_pence=gross, vat_pence=vat, net_pence=gross - vat, vat_totals=by_rate,
            payment_totals=[
                PaymentTotal(payment_method=method, sales=len(sales), gross_pence=total)
                for method, (sales, total) in sorted(payments.items())
            ],
        )

    @staticmethod
    def _found(sale_id: UUID, sale: Sale | None) -> Sale:
        if sale is None:
            raise UnknownSaleError(sale_id)
        return sale
