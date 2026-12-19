"""Order reads, confirmation, cancellation and staff status changes."""
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.core import clock
from app.core.config import get_settings
from app.core.errors import ForbiddenError, OrderNotFoundError, ReservationExpiredError
from app.integrations.contracts import InventoryClient
from app.models import Order, OrderStatus, Role
from app.services import order_status_service as status_service
from app.services.order_status_service import Actor


def _load_order(db: Session, order_id: int, actor: Actor, lock: bool = False) -> Order:
    stmt = select(Order).where(Order.id == order_id)
    if lock:
        stmt = stmt.with_for_update()  # serialises cancel / confirm / expiry on this order
    order = db.scalar(stmt)
    if actor.role == Role.STUDENT:
        # 404 (not 403) so students can't discover other students' order ids.
        if order is None or order.student_id != actor.user_id:
            raise OrderNotFoundError()
    elif actor.role == Role.STAFF:
        if order is None:
            raise OrderNotFoundError()
        if order.canteen_id != actor.canteen_id:
            raise ForbiddenError("This order belongs to a different canteen.")
    return order


def get_order(db: Session, order_id: int, actor: Actor) -> Order:
    return _load_order(db, order_id, actor)


def list_orders(
    db: Session, student_id: int, page: int, page_size: int,
    status: OrderStatus | None, from_date: date | None, to_date: date | None,
) -> tuple[list[Order], int]:
    tz = ZoneInfo(get_settings().campus_timezone)
    conds = [Order.student_id == student_id]
    if status:
        conds.append(Order.status == status)
    if from_date:
        conds.append(Order.created_at >= datetime.combine(from_date, time.min, tzinfo=tz))
    if to_date:
        conds.append(Order.created_at < datetime.combine(to_date + timedelta(days=1), time.min, tzinfo=tz))
    total = db.scalar(select(func.count()).select_from(Order).where(*conds)) or 0
    rows = db.scalars(
        select(Order).where(*conds).options(selectinload(Order.items))
        .order_by(Order.created_at.desc(), Order.id.desc())
        .offset((page - 1) * page_size).limit(page_size)
    ).all()
    return list(rows), total


def confirm_order(db: Session, order_id: int, actor: Actor, inventory: InventoryClient) -> Order:
    # Payment verification would be called HERE (integration boundary; no gateway logic in this module).
    order = _load_order(db, order_id, actor, lock=True)
    if order.status == OrderStatus.PENDING and order.reservation_expires_at <= clock.utcnow():
        status_service.transition(
            db, order, OrderStatus.EXPIRED, status_service.SYSTEM_ACTOR,
            "Reservation expired before confirmation", inventory,
        )
        db.commit()  # keep the expiry, then tell the caller
        raise ReservationExpiredError()
    status_service.transition(db, order, OrderStatus.CONFIRMED, actor, "Order confirmed", inventory)
    db.commit()
    return order


def cancel_order(
    db: Session, order_id: int, actor: Actor, reason: str | None, inventory: InventoryClient
) -> Order:
    order = _load_order(db, order_id, actor, lock=True)
    status_service.transition(db, order, OrderStatus.CANCELLED, actor, reason or "Cancelled", inventory)
    db.commit()
    return order


def staff_change_status(
    db: Session, order_id: int, actor: Actor, new_status: OrderStatus,
    reason: str | None, inventory: InventoryClient,
) -> Order:
    order = _load_order(db, order_id, actor, lock=True)
    status_service.transition(db, order, new_status, actor, reason, inventory)
    db.commit()
    return order
