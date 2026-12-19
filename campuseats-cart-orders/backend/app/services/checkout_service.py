"""Checkout: validate -> price on the backend -> reserve stock -> create order, in ONE transaction."""
import secrets
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import clock
from app.core.config import get_settings
from app.core.errors import (
    CanteenUnavailableError, EmptyCartError, FoodItemUnavailableError,
    IdempotencyConflictError, InvalidCanteenError, InvalidPickupTimeError,
)
from app.integrations.contracts import CanteenClient, CanteenInfo, InventoryClient, MenuClient
from app.models import Cart, CartStatus, Order, OrderItem, OrderStatus, OrderStatusHistory
from app.services import reservation_service


def _new_order_number(now: datetime) -> str:
    return f"CE-{now:%Y%m%d}-{secrets.token_hex(4).upper()}"


def validate_pickup_time(pickup_time: datetime, canteen: CanteenInfo) -> None:
    s, now = get_settings(), clock.utcnow()
    if pickup_time < now + timedelta(minutes=s.min_pickup_lead_minutes):
        raise InvalidPickupTimeError(f"Pickup must be at least {s.min_pickup_lead_minutes} minutes from now.")
    if pickup_time > now + timedelta(hours=s.max_pickup_advance_hours):
        raise InvalidPickupTimeError(f"Pickup can be at most {s.max_pickup_advance_hours} hours ahead.")
    local = pickup_time.astimezone(ZoneInfo(s.campus_timezone)).time()
    if not (canteen.opens_at <= local <= canteen.closes_at):
        raise InvalidPickupTimeError(
            f"{canteen.name} serves between {canteen.opens_at:%H:%M} and {canteen.closes_at:%H:%M}."
        )


def _find_by_key(db: Session, student_id: int, key: str | None) -> Order | None:
    if not key:
        return None
    return db.scalar(select(Order).where(Order.student_id == student_id, Order.idempotency_key == key))


def _replay(order: Order, canteen_id: int, pickup_time: datetime) -> Order:
    if order.canteen_id != canteen_id or order.pickup_time != pickup_time:
        raise IdempotencyConflictError()
    return order


def checkout(
    db: Session, *, student_id: int, canteen_id: int, pickup_time: datetime,
    idempotency_key: str | None, menu: MenuClient, canteens: CanteenClient, inventory: InventoryClient,
) -> Order:
    # 0. Same Idempotency-Key as before? Return the original order instead of creating another.
    previous = _find_by_key(db, student_id, idempotency_key)
    if previous:
        return _replay(previous, canteen_id, pickup_time)

    # 1. Lock the cart row. A second simultaneous checkout waits here until we commit.
    cart = db.scalar(
        select(Cart)
        .where(Cart.student_id == student_id, Cart.status == CartStatus.ACTIVE)
        .with_for_update()
    )
    if cart is None or not cart.items:
        previous = _find_by_key(db, student_id, idempotency_key)  # the winner of a race may exist now
        if previous:
            return _replay(previous, canteen_id, pickup_time)
        raise EmptyCartError()

    # 2. Canteen + pickup time.
    canteen = canteens.get_canteen(canteen_id)
    if canteen is None:
        raise InvalidCanteenError("That canteen does not exist.")
    if not canteen.is_open:
        raise CanteenUnavailableError()
    validate_pickup_time(pickup_time, canteen)

    # 3. Re-validate every item and take the CURRENT price from the menu.
    infos = menu.get_items({i.food_item_id for i in cart.items})
    problems = []
    for ci in cart.items:
        info = infos.get(ci.food_item_id)
        if info is None:
            problems.append({"food_item_id": ci.food_item_id, "reason": "no longer on the menu"})
        elif not (info.is_active and info.is_available):
            problems.append({"food_item_id": ci.food_item_id, "name": info.name, "reason": "currently unavailable"})
    if problems:
        raise FoodItemUnavailableError("Some items in your cart are unavailable.", details=problems)
    if {i.canteen_id for i in infos.values()} != {canteen_id}:
        raise InvalidCanteenError("Your cart's items do not all belong to the selected canteen.")

    # 4. Build the order with price/name SNAPSHOTS and a backend-computed total.
    now = clock.utcnow()
    order_items = [
        OrderItem(
            food_item_id=ci.food_item_id, item_name_snapshot=infos[ci.food_item_id].name,
            unit_price_snapshot_paise=infos[ci.food_item_id].price_paise, quantity=ci.quantity,
            line_total_paise=infos[ci.food_item_id].price_paise * ci.quantity,
        )
        for ci in cart.items
    ]
    subtotal = sum(i.line_total_paise for i in order_items)
    order = Order(
        order_number=_new_order_number(now), student_id=student_id, canteen_id=canteen_id,
        status=OrderStatus.PENDING, pickup_time=pickup_time, subtotal_paise=subtotal, total_paise=subtotal,
        idempotency_key=idempotency_key,
        reservation_expires_at=now + timedelta(minutes=get_settings().reservation_minutes),
        items=order_items,
    )
    order.status_history.append(OrderStatusHistory(
        previous_status=None, new_status=OrderStatus.PENDING, changed_by=f"student:{student_id}", reason="Checkout",
    ))
    db.add(order)
    db.flush()

    # 5. Reserve stock (locks stock rows, checks, decrements). Raises InsufficientStockError
    #    -> exception leaves the function -> nothing is committed -> no partial order.
    reservation_service.reserve_for_order(inventory, order)

    # 6. The cart is consumed. Commit everything together.
    cart.status = CartStatus.CHECKED_OUT
    db.commit()
    return order
