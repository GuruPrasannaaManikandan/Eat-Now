"""SQLAlchemy 2.0 ORM models for CampusEats AI Food Catalog & Inventory.

All availability and stock invariants are enforced at the PostgreSQL layer
using foreign keys, unique constraints, check constraints, and indexes.
Authentication and order-management tables are intentionally excluded so
this module plugs cleanly into the integration lead's central schema.
"""

from datetime import datetime, timezone
from decimal import Decimal
import enum

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class StockStatus(str, enum.Enum):
    IN_STOCK = "IN_STOCK"
    LOW_STOCK = "LOW_STOCK"
    OUT_OF_STOCK = "OUT_OF_STOCK"


class DayOfWeek(str, enum.Enum):
    MONDAY = "MONDAY"
    TUESDAY = "TUESDAY"
    WEDNESDAY = "WEDNESDAY"
    THURSDAY = "THURSDAY"
    FRIDAY = "FRIDAY"
    SATURDAY = "SATURDAY"
    SUNDAY = "SUNDAY"


class Campus(Base):
    __tablename__ = "campuses"

    campus_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    campus_name: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    address: Mapped[str] = mapped_column(String(255), nullable=False)
    city: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    state: Mapped[str] = mapped_column(String(80), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )

    canteens: Mapped[list["Canteen"]] = relationship(
        back_populates="campus", cascade="all, delete-orphan"
    )


class Canteen(Base):
    __tablename__ = "canteens"
    __table_args__ = (
        UniqueConstraint("campus_id", "canteen_name", name="uq_canteen_campus_name"),
    )

    canteen_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    campus_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("campuses.campus_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    canteen_name: Mapped[str] = mapped_column(String(120), nullable=False)
    location: Mapped[str] = mapped_column(String(200), nullable=False)
    contact_number: Mapped[str] = mapped_column(String(20), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )

    campus: Mapped["Campus"] = relationship(back_populates="canteens")
    food_items: Mapped[list["FoodItem"]] = relationship(
        back_populates="canteen", cascade="all, delete-orphan"
    )
    hours: Mapped[list["CanteenHours"]] = relationship(
        back_populates="canteen", cascade="all, delete-orphan"
    )


class FoodCategory(Base):
    __tablename__ = "food_categories"

    category_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    category_name: Mapped[str] = mapped_column(String(100), nullable=False, unique=True, index=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)

    food_items: Mapped[list["FoodItem"]] = relationship(back_populates="category")


class FoodItem(Base):
    __tablename__ = "food_items"
    __table_args__ = (
        CheckConstraint("price > 0", name="ck_food_items_price_positive"),
        UniqueConstraint("canteen_id", "food_name", name="uq_food_canteen_name"),
        Index("ix_food_items_canteen_category", "canteen_id", "category_id"),
        Index("ix_food_items_canteen_available", "canteen_id", "is_available"),
    )

    food_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    canteen_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("canteens.canteen_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    category_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("food_categories.category_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    food_name: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    image_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    price: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    is_available: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_vegetarian: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )

    canteen: Mapped["Canteen"] = relationship(back_populates="food_items")
    category: Mapped["FoodCategory"] = relationship(back_populates="food_items")
    inventory: Mapped["Inventory | None"] = relationship(
        back_populates="food_item",
        uselist=False,
        cascade="all, delete-orphan",
    )


class Inventory(Base):
    __tablename__ = "inventory"
    __table_args__ = (
        CheckConstraint("quantity_available >= 0", name="ck_inventory_qty_non_negative"),
        CheckConstraint("low_stock_threshold >= 0", name="ck_inventory_threshold_non_negative"),
        CheckConstraint(
            "stock_status IN ('IN_STOCK', 'LOW_STOCK', 'OUT_OF_STOCK')",
            name="ck_inventory_stock_status_valid",
        ),
        CheckConstraint("version >= 1", name="ck_inventory_version_positive"),
    )

    inventory_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    food_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("food_items.food_id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )
    quantity_available: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    low_stock_threshold: Mapped[int] = mapped_column(Integer, nullable=False, default=10)
    stock_status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=StockStatus.OUT_OF_STOCK.value, index=True
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    last_updated: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )

    food_item: Mapped["FoodItem"] = relationship(back_populates="inventory")


class CanteenHours(Base):
    __tablename__ = "canteen_hours"
    __table_args__ = (
        UniqueConstraint("canteen_id", "day_of_week", name="uq_canteen_hours_day"),
        CheckConstraint(
            "day_of_week IN ('MONDAY','TUESDAY','WEDNESDAY','THURSDAY','FRIDAY','SATURDAY','SUNDAY')",
            name="ck_canteen_hours_day_valid",
        ),
        CheckConstraint(
            "is_closed = TRUE OR (opening_time IS NOT NULL AND closing_time IS NOT NULL)",
            name="ck_canteen_hours_times_when_open",
        ),
    )

    hours_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    canteen_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("canteens.canteen_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    day_of_week: Mapped[str] = mapped_column(String(12), nullable=False)
    opening_time: Mapped[str | None] = mapped_column(String(5), nullable=True)
    closing_time: Mapped[str | None] = mapped_column(String(5), nullable=True)
    is_closed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    canteen: Mapped["Canteen"] = relationship(back_populates="hours")
