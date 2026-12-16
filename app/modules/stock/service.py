"""Public stock API. Other features must request balance changes here."""

from pydantic import BaseModel, Field

from app.modules.stock._inventory import (
    DuplicateSKUError,
    InsufficientStockError,
    ProductRepository,
)
from app.modules.stock._postgres import PostgresProductRepository, ShopRequiredError

__all__ = [
    "DuplicateSKUError", "InsufficientStockError", "PostgresProductRepository",
    "ProductRepository", "ShopRequiredError", "StockAdjustment",
]


class StockAdjustment(BaseModel):
    delta: int = Field(strict=True)
