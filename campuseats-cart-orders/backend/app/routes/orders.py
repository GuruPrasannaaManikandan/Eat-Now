from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query
from sqlalchemy.orm import Session

from app.core.dependencies import CurrentUser, require_student
from app.database.connection import get_db
from app.integrations.contracts import CanteenClient, InventoryClient, MenuClient
from app.integrations.providers import get_canteen_client, get_inventory_client, get_menu_client
from app.models import OrderStatus, Role
from app.schemas.common import ErrorResponse
from app.schemas.order import (
    CheckoutRequest, OrderListOut, OrderOut, OrderSummaryOut, ReasonRequest, TrackingOut,
)
from app.services import checkout_service, order_service
from app.services.order_status_service import Actor

router = APIRouter(prefix="/api", tags=["Checkout & Orders"], responses={401: {"model": ErrorResponse}})

Db = Annotated[Session, Depends(get_db)]
Student = Annotated[CurrentUser, Depends(require_student)]
Inventory = Annotated[InventoryClient, Depends(get_inventory_client)]


def _actor(user: CurrentUser) -> Actor:
    return Actor(role=Role.STUDENT, user_id=user.id)


@router.post(
    "/checkout", response_model=OrderOut, status_code=201, tags=["Checkout & Orders"],
    summary="Turn my cart into a PENDING order and reserve stock",
    description="Send an optional `Idempotency-Key` header. Re-sending the same key returns the same order "
    "instead of creating a second one.",
)
def checkout(
    body: CheckoutRequest, db: Db, user: Student, inventory: Inventory,
    menu: Annotated[MenuClient, Depends(get_menu_client)],
    canteens: Annotated[CanteenClient, Depends(get_canteen_client)],
    idempotency_key: Annotated[str | None, Header(max_length=100)] = None,
) -> OrderOut:
    order = checkout_service.checkout(
        db, student_id=user.id, canteen_id=body.canteen_id, pickup_time=body.pickup_time,
        idempotency_key=idempotency_key, menu=menu, canteens=canteens, inventory=inventory,
    )
    return OrderOut.model_validate(order)


@router.get("/orders", response_model=OrderListOut, summary="My order history (paginated)")
def list_orders(
    db: Db, user: Student,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=50)] = 20,
    status: OrderStatus | None = None,
    from_date: date | None = None,
    to_date: date | None = None,
) -> OrderListOut:
    rows, total = order_service.list_orders(db, user.id, page, page_size, status, from_date, to_date)
    return OrderListOut(
        items=[OrderSummaryOut.model_validate(o) for o in rows], page=page, page_size=page_size, total=total
    )


@router.get("/orders/{order_id}", response_model=OrderOut, summary="One of my orders")
def get_order(order_id: int, db: Db, user: Student) -> OrderOut:
    return OrderOut.model_validate(order_service.get_order(db, order_id, _actor(user)))


@router.post("/orders/{order_id}/confirm", response_model=OrderOut, summary="Confirm a PENDING order")
def confirm_order(order_id: int, db: Db, user: Student, inventory: Inventory) -> OrderOut:
    return OrderOut.model_validate(order_service.confirm_order(db, order_id, _actor(user), inventory))


@router.post("/orders/{order_id}/cancel", response_model=OrderOut, summary="Cancel my order")
def cancel_order(order_id: int, db: Db, user: Student, inventory: Inventory, body: ReasonRequest | None = None) -> OrderOut:
    reason = body.reason if body else None
    return OrderOut.model_validate(order_service.cancel_order(db, order_id, _actor(user), reason, inventory))


@router.get("/orders/{order_id}/tracking", response_model=TrackingOut, summary="Status + history of my order")
def track_order(
    order_id: int, db: Db, user: Student,
    canteens: Annotated[CanteenClient, Depends(get_canteen_client)],
) -> TrackingOut:
    order = order_service.get_order(db, order_id, _actor(user))
    canteen = canteens.get_canteen(order.canteen_id)
    return TrackingOut(
        order_id=order.id, order_number=order.order_number, status=order.status, canteen_id=order.canteen_id,
        canteen_name=canteen.name if canteen else None, pickup_time=order.pickup_time,
        items=order.items, total_paise=order.total_paise, status_history=order.status_history,
        created_at=order.created_at, updated_at=order.updated_at,
    )
