"""Stock module types: request bodies for stock changes, the movement history and the rule
violation."""

from datetime import datetime
from typing import Annotated, Literal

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
