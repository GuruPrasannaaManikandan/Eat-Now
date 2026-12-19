from typing import Self

from pydantic import BaseModel, Field, model_validator


class AddCartItemRequest(BaseModel):
    food_item_id: int = Field(gt=0)
    quantity: int = Field(default=1, ge=1, description="How many to add (added to any existing quantity).")


class UpdateCartItemRequest(BaseModel):
    """Send EXACTLY ONE of: `quantity` (set) or `delta` (increase/decrease, e.g. +1 / -1)."""

    quantity: int | None = Field(default=None, ge=1, description="Set the quantity. Use DELETE to remove.")
    delta: int | None = Field(default=None, description="Change quantity by this amount (not 0).")

    @model_validator(mode="after")
    def _exactly_one(self) -> Self:
        if (self.quantity is None) == (self.delta is None):
            raise ValueError("Provide exactly one of 'quantity' or 'delta'.")
        if self.delta == 0:
            raise ValueError("'delta' must not be 0.")
        return self


class CartItemOut(BaseModel):
    id: int
    food_item_id: int
    name: str
    unit_price_paise: int
    quantity: int
    line_total_paise: int
    available: bool
    issue: str | None = None


class CartOut(BaseModel):
    id: int
    status: str
    canteen_id: int | None
    items: list[CartItemOut]
    subtotal_paise: int  # counts available items only
    total_paise: int
    currency: str = "INR"
    is_checkout_ready: bool
    issues: list[str]
