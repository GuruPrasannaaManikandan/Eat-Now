"""
PROVISIONAL tables standing in for OTHER teams' modules (menu, canteens, inventory).
They live in their own metadata so Alembic never migrates them: they exist only for
local development and tests. Delete this package when the real modules are integrated.
"""
from datetime import datetime, time

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String, Time
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class ProvisionalBase(DeclarativeBase):
    pass


class DevCanteen(ProvisionalBase):
    __tablename__ = "dev_canteens"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    is_open: Mapped[bool] = mapped_column(default=True)
    opens_at: Mapped[time] = mapped_column(Time, default=time(8, 0))
    closes_at: Mapped[time] = mapped_column(Time, default=time(20, 0))


class DevMenuItem(ProvisionalBase):
    __tablename__ = "dev_menu_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    canteen_id: Mapped[int]
    name: Mapped[str] = mapped_column(String(200))
    price_paise: Mapped[int]
    is_active: Mapped[bool] = mapped_column(default=True)
    is_available: Mapped[bool] = mapped_column(default=True)


class DevStock(ProvisionalBase):
    __tablename__ = "dev_inventory_stock"
    __table_args__ = (CheckConstraint("quantity_available >= 0", name="ck_dev_stock_non_negative"),)
    food_item_id: Mapped[int] = mapped_column(primary_key=True)
    quantity_available: Mapped[int]


class DevReservation(ProvisionalBase):
    __tablename__ = "dev_inventory_reservations"
    id: Mapped[int] = mapped_column(primary_key=True)
    reservation_key: Mapped[str] = mapped_column(String(100), unique=True)
    status: Mapped[str] = mapped_column(String(20))  # RESERVED/COMMITTED/RELEASED/EXPIRED
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    lines: Mapped[list["DevReservationLine"]] = relationship(cascade="all, delete-orphan")


class DevReservationLine(ProvisionalBase):
    __tablename__ = "dev_inventory_reservation_lines"
    id: Mapped[int] = mapped_column(primary_key=True)
    reservation_id: Mapped[int] = mapped_column(ForeignKey("dev_inventory_reservations.id"))
    food_item_id: Mapped[int]
    quantity: Mapped[int]
