"""Stock module types: the request body for a balance change and its rule violation."""

from typing import Literal

from pydantic import BaseModel, Field

# Why stock changed. Each change is stored as one stock movement of this kind.
MovementKind = Literal["receipt", "adjustment", "sale", "count"]


class InsufficientStockError(Exception):
    """A stock adjustment would make the quantity negative."""


class StockAdjustment(BaseModel):
    delta: int = Field(strict=True)
