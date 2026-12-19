"""
PROVISIONAL implementations of the contracts, backed by the dev_* tables in the SAME
PostgreSQL database and the SAME session as the request.

Because they share the session, "reserve stock" and "create order" are one transaction:
if anything fails, everything rolls back. A real, separate Inventory service can't give
us that for free, so the contract requires idempotent reserve/commit/release instead.
"""
from collections.abc import Collection
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import clock
from app.core.errors import InsufficientStockError, ReservationExpiredError, ReservationFailedError
from app.integrations.contracts import CanteenInfo, MenuItemInfo, StockLine
from app.provisional.models import DevCanteen, DevMenuItem, DevReservation, DevReservationLine, DevStock


class SqlMenuClient:
    def __init__(self, db: Session) -> None:
        self.db = db

    def get_items(self, food_item_ids: Collection[int]) -> dict[int, MenuItemInfo]:
        if not food_item_ids:
            return {}
        rows = self.db.scalars(select(DevMenuItem).where(DevMenuItem.id.in_(list(food_item_ids))))
        return {
            r.id: MenuItemInfo(r.id, r.canteen_id, r.name, r.price_paise, r.is_active, r.is_available)
            for r in rows
        }


class SqlCanteenClient:
    def __init__(self, db: Session) -> None:
        self.db = db

    def get_canteen(self, canteen_id: int) -> CanteenInfo | None:
        r = self.db.get(DevCanteen, canteen_id)
        return CanteenInfo(r.id, r.name, r.is_open, r.opens_at, r.closes_at) if r else None


class SqlInventoryClient:
    def __init__(self, db: Session) -> None:
        self.db = db

    def _lock_reservation(self, key: str) -> DevReservation | None:
        return self.db.scalar(
            select(DevReservation).where(DevReservation.reservation_key == key).with_for_update()
        )

    def _lock_stock(self, item_ids: list[int]) -> dict[int, DevStock]:
        # Always lock rows in ascending id order so two checkouts can never deadlock.
        rows = self.db.scalars(
            select(DevStock)
            .where(DevStock.food_item_id.in_(sorted(item_ids)))
            .order_by(DevStock.food_item_id)
            .with_for_update()
        ).all()
        return {r.food_item_id: r for r in rows}

    def reserve(self, *, reservation_key: str, lines: list[StockLine], expires_at) -> None:
        if self._lock_reservation(reservation_key) is not None:
            return  # idempotent: already reserved for this key

        wanted: dict[int, int] = {}
        for line in lines:
            wanted[line.food_item_id] = wanted.get(line.food_item_id, 0) + line.quantity

        stock = self._lock_stock(list(wanted))  # <- SELECT ... FOR UPDATE
        # The availability check happens WHILE we hold the lock, so nobody can sneak in.
        shortages = [
            {
                "food_item_id": item_id,
                "requested": qty,
                "available": stock[item_id].quantity_available if item_id in stock else 0,
            }
            for item_id, qty in wanted.items()
            if item_id not in stock or stock[item_id].quantity_available < qty
        ]
        if shortages:
            raise InsufficientStockError("Not enough stock for one or more items.", details=shortages)

        for item_id, qty in wanted.items():
            stock[item_id].quantity_available -= qty
        reservation = DevReservation(reservation_key=reservation_key, status="RESERVED", expires_at=expires_at)
        reservation.lines = [DevReservationLine(food_item_id=i, quantity=q) for i, q in wanted.items()]
        self.db.add(reservation)
        self.db.flush()

    def commit(self, reservation_key: str) -> None:
        res = self._lock_reservation(reservation_key)
        if res is None:
            raise ReservationFailedError("No stock reservation exists for this order.")
        if res.status == "COMMITTED":
            return
        if res.status != "RESERVED" or res.expires_at <= clock.utcnow():
            raise ReservationExpiredError()
        res.status = "COMMITTED"
        self.db.flush()

    def release(self, reservation_key: str, reason: Literal["cancelled", "expired"]) -> bool:
        res = self._lock_reservation(reservation_key)
        if res is None or res.status not in ("RESERVED", "COMMITTED"):
            return False  # already released: never return stock twice
        stock = self._lock_stock([line.food_item_id for line in res.lines])
        for line in res.lines:
            stock[line.food_item_id].quantity_available += line.quantity
        res.status = "EXPIRED" if reason == "expired" else "RELEASED"
        self.db.flush()
        return True
