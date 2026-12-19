"""Stock module types: request bodies for stock changes and stock takes, the movement
history, and the rule violations."""

from collections.abc import Iterable
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field, StringConstraints, computed_field

from app.modules.catalogue.models import VatRate

# Why stock changed. Each change is stored as one stock movement of this kind.
MovementKind = Literal["receipt", "adjustment", "sale", "count"]
Note = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class InsufficientStockError(Exception):
    """A stock adjustment would make the quantity negative."""


class StockAdjustment(BaseModel):
    """A correction such as a write-off. The reason is kept as the movement's note."""

    delta: int = Field(strict=True)
    reason: Note | None = None


class Delivery(BaseModel):
    """Units received from a supplier."""

    quantity: int = Field(strict=True, gt=0)


class StockMovement(BaseModel):
    """One recorded change to a product's stock."""

    kind: MovementKind
    quantity_change: int
    note: str | None
    created_at: datetime
    stock_take_id: UUID | None = None


StockTakeStatus = Literal["open", "completed", "cancelled"]


class StockTakeOpenError(Exception):
    """The shop already has an open stock take; only one may be open at a time."""

    def __init__(self, open_id: UUID) -> None:
        super().__init__(open_id)
        self.open_id = open_id


class StockTakeClosedError(Exception):
    """The stock take is completed or cancelled, so it can't change any more."""


class UnknownStockTakeError(KeyError):
    """No stock take with this ID exists in the shop."""


class StockTakeCount(BaseModel):
    sku: str
    counted: int


class StockTake(BaseModel):
    id: UUID
    status: StockTakeStatus
    started_at: datetime
    ended_at: datetime | None = None
    counts: list[StockTakeCount] = []


class StockTakeScan(BaseModel):
    """A scan sent by the stock-take screen. The screen generates scan_id once per scan and
    resends the same ID when it retries."""

    scan_id: UUID
    barcode: str = Field(min_length=1, max_length=64)


class ScanResult(BaseModel):
    """What one scan added, and the product's running total in this stock take."""

    scan_id: UUID
    sku: str
    units_added: int
    counted: int


class CountedLine(BaseModel):
    """A counted product in a stock take review."""

    sku: str
    name: str | None  # None if the product has since been deleted from the catalogue
    counted: int
    recorded: int
    difference: int  # counted - recorded


class UncountedLine(BaseModel):
    """An active product that hasn't been scanned in this stock take yet."""

    sku: str
    name: str
    recorded: int


class StockTakeReview(BaseModel):
    stock_take: StockTake
    counted: list[CountedLine]
    not_counted: list[UncountedLine]


class CompleteStockTake(BaseModel):
    """full_count: products not scanned are set to zero. Otherwise they are left unchanged."""

    full_count: bool = False


class StockTakeAdjustment(BaseModel):
    sku: str
    quantity_change: int


class StockTakeCompletion(BaseModel):
    """The completed stock take and the count movement written for each product it changed."""

    stock_take: StockTake
    adjustments: list[StockTakeAdjustment]


SaleStatus = Literal["open", "completed", "cancelled"]


class UnknownSaleError(KeyError):
    """No sale with this ID exists in the shop."""


class SaleClosedError(Exception):
    """The sale is completed or cancelled, so it can't change any more."""


class ArchivedProductError(Exception):
    """The product is archived, so it can't be sold."""


class UnpricedProductError(Exception):
    """The product has no price, so it can't be sold."""


class UnknownSaleLineError(Exception):
    """The sale has no line with this ID."""


class SaleCompletedError(Exception):
    """The sale was completed, so it can't be cancelled."""


class EmptySaleError(Exception):
    """The sale has no lines, so there is nothing to complete."""


PaymentMethod = Literal["cash", "card", "other"]
VAT_RATES = {
    VatRate.STANDARD: Decimal("0.20"), VatRate.REDUCED: Decimal("0.05"),
    VatRate.ZERO: Decimal(0), VatRate.EXEMPT: Decimal(0),
}


def vat_in(gross_pence: int, vat_rate: VatRate) -> int:
    """The VAT included in a VAT-inclusive amount: gross x rate / (1 + rate), to the penny."""
    rate = VAT_RATES[vat_rate]
    return int((gross_pence * rate / (1 + rate)).quantize(Decimal(1), ROUND_HALF_UP))


class VatTotal(BaseModel):
    vat_rate: VatRate
    gross_pence: int
    vat_pence: int
    net_pence: int


def vat_totals(lines: Iterable[tuple[VatRate, int]]) -> list[VatTotal]:
    """Gross, VAT and net per VAT rate for (rate, line total) pairs. VAT is worked out on each
    line, to the penny, then added up."""
    totals: dict[VatRate, tuple[int, int]] = {}
    for rate, line_total in lines:
        gross, vat = totals.get(rate, (0, 0))
        totals[rate] = (gross + line_total, vat + vat_in(line_total, rate))
    return [VatTotal(vat_rate=rate, gross_pence=gross, vat_pence=vat, net_pence=gross - vat)
            for rate, (gross, vat) in sorted(totals.items())]


class CompleteSale(BaseModel):
    payment_method: PaymentMethod


class RecountItem(BaseModel):
    sku: str
    name: str | None
    quantity: int


class SaleLine(BaseModel):
    """One scan at the till, with the price and VAT rate as charged."""

    id: UUID
    scan_id: UUID
    sku: str
    name: str
    units: int
    unit_price_pence: int
    vat_rate: VatRate
    line_total_pence: int


class Sale(BaseModel):
    id: UUID
    status: SaleStatus
    opened_at: datetime
    closed_at: datetime | None = None
    payment_method: PaymentMethod | None = None
    lines: list[SaleLine] = []

    @computed_field  # type: ignore[prop-decorator]
    @property
    def total_pence(self) -> int:
        return sum(line.line_total_pence for line in self.lines)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def vat_totals(self) -> list[VatTotal]:
        return vat_totals((line.vat_rate, line.line_total_pence) for line in self.lines)


class SaleScan(BaseModel):
    """A scan sent by the till. The till generates scan_id once per scan and resends the
    same ID when it retries."""

    scan_id: UUID
    barcode: str = Field(min_length=1, max_length=64)


class NewSaleLine(BaseModel):
    """What the service asks the store to add for a scan."""

    scan_id: UUID
    sku: str
    name: str
    units: int
    unit_price_pence: int
    vat_rate: VatRate


# Business days run midnight to midnight in the shop's time zone. Every shop is in the UK for
# now; make this a shop setting before selling elsewhere.
SHOP_TIME_ZONE = "Europe/London"


class SoldLine(BaseModel):
    """A line of a completed sale, as the daily summary needs it."""

    sale_id: UUID
    payment_method: PaymentMethod
    vat_rate: VatRate
    line_total_pence: int


class PaymentTotal(BaseModel):
    payment_method: PaymentMethod
    sales: int
    gross_pence: int


class DailySalesSummary(BaseModel):
    """Takings for one business day: completed sales only, without removed lines."""

    business_date: date
    time_zone: str
    sales: int
    gross_pence: int
    vat_pence: int
    net_pence: int
    vat_totals: list[VatTotal]
    payment_totals: list[PaymentTotal]
