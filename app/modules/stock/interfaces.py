"""Stock abstractions. Controllers depend on ProductServiceInterface and the service depends on
StockStore; service.py and repository.py implement them, and app.__main__ wires the concrete
classes together (Dependency Inversion Principle)."""

from abc import ABC, abstractmethod
from datetime import date
from uuid import UUID

from app.modules.catalogue.models import (
    NewProduct,
    Product,
    ProductChanges,
    ScannedProduct,
)
from app.modules.stock.models import (
    DailySalesSummary,
    MovementKind,
    NewSaleLine,
    PaymentMethod,
    RecountItem,
    Sale,
    SaleLine,
    SaleScan,
    ScanResult,
    SoldLine,
    StockMovement,
    StockTake,
    StockTakeCompletion,
    StockTakeReview,
    StockTakeScan,
)


class StockStore(ABC):
    """Stock levels for the current shop. A product with no level holds zero units."""

    @abstractmethod
    def quantities(self, skus: list[str]) -> dict[str, int]: ...

    @abstractmethod
    def adjust(
        self, sku: str, delta: int, kind: MovementKind, note: str | None = None,
    ) -> int | None:
        """Apply the delta and record it as one movement of this kind, with the note, in the
        same transaction. A decrease must leave the quantity at zero or above: otherwise
        nothing is written and None is returned. Returns the new quantity."""

    @abstractmethod
    def movements(self, sku: str, *, limit: int, offset: int) -> list[StockMovement]:
        """The product's movements, newest first."""

    @abstractmethod
    def below_zero(self) -> dict[str, int]:
        """Products whose recorded stock is below zero (sold while the record said none)."""

    @abstractmethod
    def has_record(self, sku: str) -> bool:
        """Whether the product has ever been stocked."""


class ProductServiceInterface(ABC):
    """Products with their stock. This is the only writer of stock: other features change
    stock by calling adjust_stock, never by writing the stock database."""

    @abstractmethod
    def create(self, product: NewProduct | Product) -> Product:
        """Raises ShopRequiredError without a shop, DuplicateSKUError if the SKU exists."""

    @abstractmethod
    def list_all(
        self, *, sku: str | None = None, archived: bool | None = None,
        limit: int = 50, offset: int = 0, search: str | None = None,
    ) -> list[Product]: ...

    @abstractmethod
    def get(self, sku: str) -> Product:
        """Raises ProductNotFoundError if the SKU doesn't exist."""

    @abstractmethod
    def update(self, sku: str, changes: ProductChanges) -> Product:
        """Raises ProductNotFoundError if the SKU doesn't exist."""

    @abstractmethod
    def lookup(self, barcode: str) -> ScannedProduct:
        """Scanner lookup: the product, its stock and how many units one scan counts as.

        Raises UnknownBarcodeError if no product in the shop has this barcode.
        """

    @abstractmethod
    def adjust_stock(
        self, sku: str, delta: int, kind: MovementKind = "adjustment", note: str | None = None,
    ) -> Product:
        """Change stock and record why. Stock can't go below zero: raises
        InsufficientStockError instead. Raises ProductNotFoundError for an unknown SKU."""

    @abstractmethod
    def history(self, sku: str, *, limit: int = 50, offset: int = 0) -> list[StockMovement]:
        """The product's stock movements, newest first. Raises ProductNotFoundError if the SKU
        doesn't exist in this shop."""

    @abstractmethod
    def recount_list(self) -> list[RecountItem]:
        """Products whose recorded stock is below zero, to count again."""

    @abstractmethod
    def retire(self, sku: str) -> Product | None:
        """Archive a product that has ever been stocked, otherwise delete it.

        Returns the archived product, or None when it was deleted.
        """


class StockTakeStore(ABC):
    """Stock takes, their counts and scans for the current shop."""

    @abstractmethod
    def has_shop(self) -> bool:
        """Whether the transaction is scoped to a shop."""

    @abstractmethod
    def start(self) -> StockTake | UUID:
        """Open a stock take, or return the ID of the shop's open one if there is one."""

    @abstractmethod
    def get(self, stock_take_id: UUID) -> StockTake | None:
        """The stock take with its counts, or None if the shop has no such stock take."""

    @abstractmethod
    def cancel(self, stock_take_id: UUID) -> StockTake | None:
        """Mark an open stock take cancelled, keeping its counts. Returns the cancelled stock
        take, or None if it doesn't exist or isn't open."""

    @abstractmethod
    def scan(self, stock_take_id: UUID, scan_id: UUID, sku: str, units: int) -> ScanResult | None:
        """Add units to the product's count once per scan_id, and return the scan's result.
        A scan_id already recorded returns its original result. Returns None if the stock
        take doesn't exist, and raises StockTakeClosedError if it is no longer open."""

    @abstractmethod
    def complete(self, stock_take_id: UUID, *, full_count: bool) -> StockTakeCompletion | None:
        """Complete an open stock take in one transaction. Each counted product is set to
        its count plus the non-count movements since it was last scanned, so sales made
        during the count aren't lost. With full_count, stocked products that weren't
        scanned are set to zero. One count movement, linked to the stock take, is written
        per product that changes. Completing a completed stock take returns the same result
        and writes nothing. Returns None if the stock take doesn't exist; raises
        StockTakeClosedError if it was cancelled."""


class StockTakeServiceInterface(ABC):
    """Stock takes: counting stock by scanning. Nothing changes stock until completion."""

    @abstractmethod
    def start(self) -> StockTake:
        """Raises ShopRequiredError without a shop, StockTakeOpenError if one is open."""

    @abstractmethod
    def get(self, stock_take_id: UUID) -> StockTake:
        """Raises UnknownStockTakeError."""

    @abstractmethod
    def cancel(self, stock_take_id: UUID) -> StockTake:
        """Counts are kept for reference and stock doesn't change. Raises
        UnknownStockTakeError, or StockTakeClosedError if it is already closed."""

    @abstractmethod
    def scan(self, stock_take_id: UUID, scan: StockTakeScan) -> ScanResult:
        """Add one scan of the barcode (its units_per_scan) to the product's count. Raises
        UnknownBarcodeError, UnknownStockTakeError or StockTakeClosedError."""

    @abstractmethod
    def review(self, stock_take_id: UUID) -> StockTakeReview:
        """Counted against recorded stock for each counted product, and the active products
        not counted yet. Raises UnknownStockTakeError."""

    @abstractmethod
    def complete(self, stock_take_id: UUID, *, full_count: bool = False) -> StockTakeCompletion:
        """See StockTakeStore.complete. Raises UnknownStockTakeError, or StockTakeClosedError
        if the stock take was cancelled."""


class SaleStore(ABC):
    """Till sales for the current shop."""

    @abstractmethod
    def has_shop(self) -> bool:
        """Whether the transaction is scoped to a shop."""

    @abstractmethod
    def open(self) -> Sale:
        """Create an open sale."""

    @abstractmethod
    def get(self, sale_id: UUID) -> Sale | None:
        """The sale with its lines, or None if the shop has no such sale."""

    @abstractmethod
    def add_line(self, sale_id: UUID, line: NewSaleLine) -> SaleLine | None:
        """Add the line once per scan_id and return it; a scan_id already in the sale
        returns its original line. Returns None if the sale doesn't exist, and raises
        SaleClosedError if it is no longer open."""

    @abstractmethod
    def complete(self, sale_id: UUID, payment_method: PaymentMethod) -> Sale | None:
        """In one transaction: one sale movement per line takes its units out of stock (stock
        may go below zero), and the sale is marked completed with the payment method.
        Completing a completed sale returns it unchanged and writes nothing. Returns None if
        the sale doesn't exist; raises SaleClosedError if it was cancelled and EmptySaleError
        if it has no lines."""

    @abstractmethod
    def remove_line(self, sale_id: UUID, line_id: UUID) -> Sale | None:
        """Mark the line removed and return the sale without it. Removing a removed line
        returns the sale and writes nothing. Returns None if the sale doesn't exist; raises
        UnknownSaleLineError if the sale has no such line and SaleClosedError if the sale is
        no longer open."""

    @abstractmethod
    def cancel(self, sale_id: UUID) -> Sale | None:
        """Mark an open sale cancelled. Cancelling a cancelled sale returns it unchanged.
        Returns None if the sale doesn't exist; raises SaleCompletedError if it was
        completed."""

    @abstractmethod
    def sold_lines(self, business_date: date, time_zone: str) -> list[SoldLine]:
        """The lines, not removed, of sales completed on that date, midnight to midnight in
        the time zone (a day can be 23 or 25 hours when the clocks change)."""


class SaleServiceInterface(ABC):
    """Till sales: a basket of scanned items, completed with a payment method."""

    @abstractmethod
    def open(self) -> Sale:
        """Start a new sale. Raises ShopRequiredError without a shop."""

    @abstractmethod
    def get(self, sale_id: UUID) -> Sale:
        """Raises UnknownSaleError."""

    @abstractmethod
    def scan(self, sale_id: UUID, scan: SaleScan) -> SaleLine:
        """Add a line for one scan of the barcode: units_per_scan units at the product's
        current price and VAT rate. Stock doesn't change until the sale completes. Raises
        UnknownBarcodeError, ArchivedProductError, UnpricedProductError, UnknownSaleError or
        SaleClosedError."""

    @abstractmethod
    def complete(self, sale_id: UUID, payment_method: PaymentMethod) -> Sale:
        """See SaleStore.complete. Raises UnknownSaleError, SaleClosedError or
        EmptySaleError."""

    @abstractmethod
    def remove_line(self, sale_id: UUID, line_id: UUID) -> Sale:
        """Drop a line from an open sale's basket and total; stock is untouched. See
        SaleStore.remove_line. Raises UnknownSaleError, UnknownSaleLineError or
        SaleClosedError."""

    @abstractmethod
    def cancel(self, sale_id: UUID) -> Sale:
        """Cancel an open sale; stock is untouched. A retry returns the same sale. Raises
        UnknownSaleError or SaleCompletedError."""

    @abstractmethod
    def daily_summary(self, business_date: date) -> DailySalesSummary:
        """Takings for one UK business day: gross, VAT and net per VAT rate and totals per
        payment method, from completed sales without removed lines. VAT is rounded per line."""
