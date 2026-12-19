"""Thin, order-aware wrappers around the Inventory contract."""
from typing import Literal

from app.integrations.contracts import InventoryClient, StockLine
from app.models import Order


def reservation_key(order: Order) -> str:
    """Same order -> same key, so retries can never reserve stock twice."""
    return f"order-{order.order_number}"


def reserve_for_order(inventory: InventoryClient, order: Order) -> None:
    lines = [StockLine(i.food_item_id, i.quantity) for i in order.items]
    inventory.reserve(
        reservation_key=reservation_key(order), lines=lines, expires_at=order.reservation_expires_at
    )


def commit_for_order(inventory: InventoryClient, order: Order) -> None:
    inventory.commit(reservation_key(order))


def release_for_order(
    inventory: InventoryClient, order: Order, reason: Literal["cancelled", "expired"]
) -> bool:
    return inventory.release(reservation_key(order), reason)
