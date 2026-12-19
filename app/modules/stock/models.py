"""Stock module types: request bodies for stock changes and stock takes, the movement
history, and the rule violations."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field, StringConstraints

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
