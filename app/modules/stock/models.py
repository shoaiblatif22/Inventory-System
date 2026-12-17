"""Stock module types: the request body for a balance change and its rule violation."""

from pydantic import BaseModel, Field


class InsufficientStockError(Exception):
    """A stock adjustment would make the quantity negative."""


class StockAdjustment(BaseModel):
    delta: int = Field(strict=True)
