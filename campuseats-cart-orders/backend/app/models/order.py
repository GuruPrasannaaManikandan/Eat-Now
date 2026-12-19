from datetime import datetime

from sqlalchemy import (
    CheckConstraint, DateTime, Enum, ForeignKey, Index, String, UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core import clock
from app.database.base import Base
from app.models.enums import OrderStatus


def _now() -> datetime:
    return clock.utcnow()


def _status_col(name: str, nullable: bool = False):
    return mapped_column(
        Enum(OrderStatus, native_enum=False, length=20, create_constraint=True, name=name),
        nullable=nullable,
    )


class Order(Base):
    """Money is stored as integer paise (1 INR = 100 paise). Never floats."""

    __tablename__ = "orders"
    __table_args__ = (
        UniqueConstraint("student_id", "idempotency_key", name="uq_orders_student_idempotency"),
        CheckConstraint("subtotal_paise >= 0", name="ck_orders_subtotal_non_negative"),
        CheckConstraint("total_paise >= 0", name="ck_orders_total_non_negative"),
        Index("ix_orders_student_created", "student_id", "created_at"),
        Index("ix_orders_status_reservation_expiry", "status", "reservation_expires_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    order_number: Mapped[str] = mapped_column(String(32), unique=True)
    student_id: Mapped[int] = mapped_column(index=True)  # Auth module's user: no FK
    canteen_id: Mapped[int] = mapped_column(index=True)  # Canteen module: no FK
    status: Mapped[OrderStatus] = _status_col("order_status")
    pickup_time: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    subtotal_paise: Mapped[int]
    total_paise: Mapped[int]
    idempotency_key: Mapped[str | None] = mapped_column(String(100))
    reservation_expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    items: Mapped[list["OrderItem"]] = relationship(
        back_populates="order", cascade="all, delete-orphan", order_by="OrderItem.id"
    )
    status_history: Mapped[list["OrderStatusHistory"]] = relationship(
        back_populates="order", cascade="all, delete-orphan", order_by="OrderStatusHistory.id"
    )

    @property
    def item_count(self) -> int:
        return sum(i.quantity for i in self.items)


class OrderItem(Base):
    """Snapshot of what was bought. Later menu edits must NOT change old orders."""

    __tablename__ = "order_items"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="ck_order_items_quantity_positive"),
        CheckConstraint("unit_price_snapshot_paise >= 0", name="ck_order_items_price_non_negative"),
        CheckConstraint(
            "line_total_paise = unit_price_snapshot_paise * quantity", name="ck_order_items_line_total"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"), index=True)
    food_item_id: Mapped[int]
    item_name_snapshot: Mapped[str] = mapped_column(String(200))
    unit_price_snapshot_paise: Mapped[int]
    quantity: Mapped[int]
    line_total_paise: Mapped[int]

    order: Mapped[Order] = relationship(back_populates="items")


class OrderStatusHistory(Base):
    __tablename__ = "order_status_history"

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"), index=True)
    previous_status: Mapped[OrderStatus | None] = _status_col("history_previous_status", nullable=True)
    new_status: Mapped[OrderStatus] = _status_col("history_new_status")
    changed_by: Mapped[str] = mapped_column(String(50))  # e.g. "student:5", "staff:2", "system"
    reason: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    order: Mapped[Order] = relationship(back_populates="status_history")
