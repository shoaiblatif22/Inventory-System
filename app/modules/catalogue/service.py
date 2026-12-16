"""Public catalogue product representation."""

from pydantic import BaseModel, ConfigDict, Field


class Product(BaseModel):
    """Immutable product snapshot; stock owns the persisted quantity."""

    model_config = ConfigDict(frozen=True)

    sku: str = Field(min_length=1)
    name: str = Field(min_length=1)
    quantity: int = Field(default=0, strict=True, ge=0)
