from datetime import date, datetime

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from app.models.enums import OrderStatus


class CheckoutRequest(BaseModel):
    canteen_id: int = Field(gt=0)
    pickup_time: AwareDatetime = Field(description="ISO-8601 with timezone, e.g. 2026-12-20T12:30:00+05:30")


class ReasonRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=255)


class StaffStatusUpdateRequest(BaseModel):
    status: OrderStatus
    reason: str | None = Field(default=None, max_length=255)


class OrderItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    food_item_id: int
    item_name_snapshot: str
    unit_price_snapshot_paise: int
    quantity: int
    line_total_paise: int


class StatusHistoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    previous_status: OrderStatus | None
    new_status: OrderStatus
    changed_by: str
    reason: str | None
    created_at: datetime


class OrderOut(BaseModel):
    """Full order. Also used as the checkout response."""

    model_config = ConfigDict(from_attributes=True)
    id: int
    order_number: str
    status: OrderStatus
    canteen_id: int
    pickup_time: datetime
    items: list[OrderItemOut]
    subtotal_paise: int
    total_paise: int
    currency: str = "INR"
    reservation_expires_at: datetime
    created_at: datetime
    updated_at: datetime
    confirmed_at: datetime | None
    cancelled_at: datetime | None


class OrderSummaryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    order_number: str
    status: OrderStatus
    canteen_id: int
    pickup_time: datetime
    item_count: int
    total_paise: int
    created_at: datetime


class OrderListOut(BaseModel):
    items: list[OrderSummaryOut]
    page: int
    page_size: int
    total: int


class TrackingOut(BaseModel):
    order_id: int
    order_number: str
    status: OrderStatus
    canteen_id: int
    canteen_name: str | None
    pickup_time: datetime
    items: list[OrderItemOut]
    total_paise: int
    currency: str = "INR"
    status_history: list[StatusHistoryOut]
    created_at: datetime
    updated_at: datetime


class OrderListQuery(BaseModel):
    page: int = 1
    page_size: int = 20
    status: OrderStatus | None = None
    from_date: date | None = None
    to_date: date | None = None
