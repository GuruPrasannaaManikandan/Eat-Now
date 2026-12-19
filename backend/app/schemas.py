"""Pydantic v2 schemas and strict input validation for CampusEats AI."""

from datetime import datetime
from decimal import Decimal
import re
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models import DayOfWeek, StockStatus

TIME_HHMM_PATTERN = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
PHONE_PATTERN = re.compile(r"^[0-9+\-\s]{7,20}$")
ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{3,32}$")


def _validate_id(value: str) -> str:
    cleaned = value.strip()
    if not ID_PATTERN.match(cleaned):
        raise ValueError("ID must be 3-32 characters (letters, numbers, '_' or '-')")
    return cleaned


def _validate_http_url(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    if not (cleaned.startswith("http://") or cleaned.startswith("https://")):
        raise ValueError("image_url must start with http:// or https://")
    return cleaned


# ---------------------------------------------------------------------------
# Campus Schemas
# ---------------------------------------------------------------------------

class CampusBase(BaseModel):
    campus_name: str = Field(..., min_length=2, max_length=120)
    address: str = Field(..., min_length=2, max_length=255)
    city: str = Field(..., min_length=2, max_length=80)
    state: str = Field(..., min_length=2, max_length=80)
    is_active: bool = True


class CampusCreate(CampusBase):
    campus_id: str | None = Field(default=None, description="Optional custom ID (e.g. CAMP003)")

    @field_validator("campus_id")
    @classmethod
    def check_id(cls, v: str | None) -> str | None:
        return _validate_id(v) if v is not None else None


class CampusUpdate(BaseModel):
    campus_name: str | None = Field(default=None, min_length=2, max_length=120)
    address: str | None = Field(default=None, min_length=2, max_length=255)
    city: str | None = Field(default=None, min_length=2, max_length=80)
    state: str | None = Field(default=None, min_length=2, max_length=80)
    is_active: bool | None = None


class CampusRead(CampusBase):
    model_config = ConfigDict(from_attributes=True)

    campus_id: str
    created_at: datetime
    updated_at: datetime


# ---------------------------------------------------------------------------
# Canteen Hours Schemas
# ---------------------------------------------------------------------------

class CanteenHoursBase(BaseModel):
    day_of_week: DayOfWeek
    opening_time: str | None = Field(default=None, examples=["07:00"])
    closing_time: str | None = Field(default=None, examples=["20:00"])
    is_closed: bool = False

    @field_validator("opening_time", "closing_time")
    @classmethod
    def check_time_format(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = v.strip()
        if not TIME_HHMM_PATTERN.match(cleaned):
            raise ValueError("Time must be in 24-hour HH:MM format (e.g. 08:30)")
        return cleaned

    @model_validator(mode="after")
    def check_open_close_consistency(self) -> "CanteenHoursBase":
        if self.is_closed:
            self.opening_time = None
            self.closing_time = None
        else:
            if not self.opening_time or not self.closing_time:
                raise ValueError("opening_time and closing_time are required when is_closed is false")
            if self.opening_time >= self.closing_time:
                raise ValueError("opening_time must be earlier than closing_time")
        return self


class CanteenHoursUpsert(CanteenHoursBase):
    hours_id: str | None = None

    @field_validator("hours_id")
    @classmethod
    def check_id(cls, v: str | None) -> str | None:
        return _validate_id(v) if v is not None else None


class CanteenHoursRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    hours_id: str
    canteen_id: str
    day_of_week: DayOfWeek
    opening_time: str | None
    closing_time: str | None
    is_closed: bool


# ---------------------------------------------------------------------------
# Canteen Schemas
# ---------------------------------------------------------------------------

class CanteenBase(BaseModel):
    campus_id: str = Field(..., min_length=3, max_length=32)
    canteen_name: str = Field(..., min_length=2, max_length=120)
    location: str = Field(..., min_length=2, max_length=200)
    contact_number: str = Field(..., min_length=7, max_length=20)
    is_active: bool = True

    @field_validator("contact_number")
    @classmethod
    def check_phone(cls, v: str) -> str:
        cleaned = v.strip()
        if not PHONE_PATTERN.match(cleaned):
            raise ValueError("contact_number must contain 7-20 digits, spaces, '+' or '-'")
        return cleaned


class CanteenCreate(CanteenBase):
    canteen_id: str | None = None

    @field_validator("canteen_id")
    @classmethod
    def check_id(cls, v: str | None) -> str | None:
        return _validate_id(v) if v is not None else None


class CanteenUpdate(BaseModel):
    canteen_name: str | None = Field(default=None, min_length=2, max_length=120)
    location: str | None = Field(default=None, min_length=2, max_length=200)
    contact_number: str | None = Field(default=None, min_length=7, max_length=20)
    is_active: bool | None = None

    @field_validator("contact_number")
    @classmethod
    def check_phone(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = v.strip()
        if not PHONE_PATTERN.match(cleaned):
            raise ValueError("contact_number must contain 7-20 digits, spaces, '+' or '-'")
        return cleaned


class CanteenOpenStatus(BaseModel):
    canteen_id: str
    is_open_now: bool
    status_reason: str
    evaluated_at: datetime
    timezone: str
    today_hours: CanteenHoursRead | None = None


class CanteenRead(CanteenBase):
    model_config = ConfigDict(from_attributes=True)

    canteen_id: str
    campus_name: str | None = None
    is_open_now: bool = False
    hours_reason: str = "UNKNOWN"
    today_hours: CanteenHoursRead | None = None
    created_at: datetime
    updated_at: datetime


class CanteenDetailRead(CanteenRead):
    hours: list[CanteenHoursRead] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Food Category Schemas
# ---------------------------------------------------------------------------

class FoodCategoryBase(BaseModel):
    category_name: str = Field(..., min_length=2, max_length=100)
    description: str | None = Field(default=None, max_length=500)


class FoodCategoryCreate(FoodCategoryBase):
    category_id: str | None = None

    @field_validator("category_id")
    @classmethod
    def check_id(cls, v: str | None) -> str | None:
        return _validate_id(v) if v is not None else None


class FoodCategoryUpdate(BaseModel):
    category_name: str | None = Field(default=None, min_length=2, max_length=100)
    description: str | None = Field(default=None, max_length=500)


class FoodCategoryRead(FoodCategoryBase):
    model_config = ConfigDict(from_attributes=True)

    category_id: str


# ---------------------------------------------------------------------------
# Inventory Schemas
# ---------------------------------------------------------------------------

class InventoryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    inventory_id: str
    food_id: str
    quantity_available: int
    low_stock_threshold: int
    stock_status: StockStatus
    version: int
    last_updated: datetime


class InventoryDetailRead(InventoryRead):
    food_name: str
    canteen_id: str
    canteen_name: str
    category_id: str
    is_available: bool
    is_orderable: bool
    availability_reason: str


class InventorySetRequest(BaseModel):
    """Set exact stock quantity and/or low-stock threshold (owner dashboard)."""
    quantity_available: int = Field(..., ge=0, le=100000)
    low_stock_threshold: int | None = Field(default=None, ge=0, le=100000)
    expected_version: int | None = Field(
        default=None,
        ge=1,
        description="Optional optimistic locking guard. If mismatched, returns 409 Conflict.",
    )


class InventoryAdjustRequest(BaseModel):
    """Atomically increment (restock) or decrement (deduct) stock."""
    delta: int = Field(..., ge=-10000, le=10000)
    reason: str | None = Field(default=None, max_length=200)

    @field_validator("delta")
    @classmethod
    def check_non_zero(cls, v: int) -> int:
        if v == 0:
            raise ValueError("delta cannot be zero")
        return v


class StockReservationItem(BaseModel):
    food_id: str = Field(..., min_length=3, max_length=32)
    quantity: int = Field(..., gt=0, le=1000)


class StockBatchDeductRequest(BaseModel):
    """Atomic multi-item deduction contract for the Order Management module."""
    items: list[StockReservationItem] = Field(..., min_length=1, max_length=50)

    @model_validator(mode="after")
    def check_unique_food_ids(self) -> "StockBatchDeductRequest":
        ids = [item.food_id for item in self.items]
        if len(ids) != len(set(ids)):
            raise ValueError("Duplicate food_id entries are not allowed in a single batch; combine quantities.")
        return self


class StockBatchReleaseRequest(BaseModel):
    """Atomic multi-item release/restock contract (e.g. cancelled order)."""
    items: list[StockReservationItem] = Field(..., min_length=1, max_length=50)

    @model_validator(mode="after")
    def check_unique_food_ids(self) -> "StockBatchReleaseRequest":
        ids = [item.food_id for item in self.items]
        if len(ids) != len(set(ids)):
            raise ValueError("Duplicate food_id entries are not allowed in a single batch; combine quantities.")
        return self


class StockBatchResult(BaseModel):
    success: bool
    updated_items: list[InventoryRead]


# ---------------------------------------------------------------------------
# Food Item Schemas
# ---------------------------------------------------------------------------

PriceDecimal = Annotated[Decimal, Field(gt=0, max_digits=10, decimal_places=2)]


class FoodItemCreate(BaseModel):
    food_id: str | None = None
    canteen_id: str = Field(..., min_length=3, max_length=32)
    category_id: str = Field(..., min_length=3, max_length=32)
    food_name: str = Field(..., min_length=2, max_length=120)
    description: str | None = Field(default=None, max_length=1000)
    image_url: str | None = Field(default=None, max_length=500)
    price: PriceDecimal
    is_available: bool = True
    is_vegetarian: bool = True
    initial_quantity: int = Field(default=0, ge=0, le=100000)
    low_stock_threshold: int = Field(default=10, ge=0, le=100000)

    @field_validator("food_id")
    @classmethod
    def check_id(cls, v: str | None) -> str | None:
        return _validate_id(v) if v is not None else None

    @field_validator("image_url")
    @classmethod
    def check_image_url(cls, v: str | None) -> str | None:
        return _validate_http_url(v)


class FoodItemUpdate(BaseModel):
    category_id: str | None = Field(default=None, min_length=3, max_length=32)
    food_name: str | None = Field(default=None, min_length=2, max_length=120)
    description: str | None = Field(default=None, max_length=1000)
    image_url: str | None = Field(default=None, max_length=500)
    price: PriceDecimal | None = None
    is_available: bool | None = None
    is_vegetarian: bool | None = None

    @field_validator("image_url")
    @classmethod
    def check_image_url(cls, v: str | None) -> str | None:
        return _validate_http_url(v)


class FoodAvailabilityToggle(BaseModel):
    is_available: bool


class FoodAvailabilityCheck(BaseModel):
    """Real-time availability snapshot computed strictly from PostgreSQL."""
    food_id: str
    canteen_id: str
    is_available: bool
    quantity_available: int
    stock_status: StockStatus
    is_canteen_open: bool
    is_orderable: bool
    availability_reason: str
    checked_at: datetime


class FoodItemRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    food_id: str
    canteen_id: str
    canteen_name: str
    campus_id: str
    campus_name: str
    category_id: str
    category_name: str
    food_name: str
    description: str | None
    image_url: str | None
    price: Decimal
    is_available: bool
    is_vegetarian: bool
    quantity_available: int
    low_stock_threshold: int
    stock_status: StockStatus
    inventory_version: int
    is_canteen_open: bool
    is_orderable: bool
    availability_reason: str
    last_updated: datetime | None
    created_at: datetime
    updated_at: datetime


class FoodCatalogPage(BaseModel):
    items: list[FoodItemRead]
    total: int
    limit: int
    offset: int


# ---------------------------------------------------------------------------
# Canteen Owner Dashboard Schemas
# ---------------------------------------------------------------------------

class CategoryBreakdownItem(BaseModel):
    category_id: str
    category_name: str
    total_items: int
    available_items: int
    out_of_stock_items: int
    total_units: int


class LowStockAlertItem(BaseModel):
    food_id: str
    food_name: str
    category_name: str
    quantity_available: int
    low_stock_threshold: int
    stock_status: StockStatus
    last_updated: datetime


class CanteenDashboardRead(BaseModel):
    canteen_id: str
    canteen_name: str
    campus_id: str
    campus_name: str
    is_active: bool
    is_open_now: bool
    hours_reason: str
    today_hours: CanteenHoursRead | None
    total_food_items: int
    orderable_items: int
    manually_disabled_items: int
    in_stock_count: int
    low_stock_count: int
    out_of_stock_count: int
    total_units_in_stock: int
    low_stock_alerts: list[LowStockAlertItem]
    category_breakdown: list[CategoryBreakdownItem]
    generated_at: datetime
