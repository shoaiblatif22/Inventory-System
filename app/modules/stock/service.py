"""Public stock API. Other features must request balance changes here."""

from pydantic import BaseModel, Field

from app.modules.stock._inventory import (
    DuplicateSKUError,
    InsufficientStockError,
    ProductRepository,
)

__all__ = ["DuplicateSKUError", "InsufficientStockError", "ProductRepository", "StockAdjustment"]


class StockAdjustment(BaseModel):
    delta: int = Field(strict=True)
