"""
THE ORDER STATE MACHINE. Edit TRANSITIONS to change the rules; nothing else needs touching.

    PENDING   -> CONFIRMED  (student owner or canteen staff)
    PENDING   -> CANCELLED  (student owner or staff)
    PENDING   -> EXPIRED    (system only: reservation timed out)
    PENDING   -> REJECTED   (staff)
    CONFIRMED -> PREPARING  (staff)
    CONFIRMED -> CANCELLED  (staff; student too if STUDENT_CAN_CANCEL_CONFIRMED=true)
    PREPARING -> READY      (staff)
    READY     -> COMPLETED  (staff)

Every status change in the app MUST go through `transition()`.
"""
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.core import clock
from app.core.config import get_settings
from app.core.errors import ForbiddenError, InvalidStatusTransitionError
from app.integrations.contracts import InventoryClient
from app.models import Order, OrderStatus, OrderStatusHistory, Role
from app.services import reservation_service

S, R = OrderStatus, Role

TRANSITIONS: dict[tuple[OrderStatus, OrderStatus], frozenset[Role]] = {
    (S.PENDING, S.CONFIRMED): frozenset({R.STUDENT, R.STAFF}),
    (S.PENDING, S.CANCELLED): frozenset({R.STUDENT, R.STAFF}),
    (S.PENDING, S.EXPIRED): frozenset({R.SYSTEM}),
    (S.PENDING, S.REJECTED): frozenset({R.STAFF}),
    (S.CONFIRMED, S.PREPARING): frozenset({R.STAFF}),
    (S.CONFIRMED, S.CANCELLED): frozenset({R.STUDENT, R.STAFF}),
    (S.PREPARING, S.READY): frozenset({R.STAFF}),
    (S.READY, S.COMPLETED): frozenset({R.STAFF}),
}


@dataclass(frozen=True)
class Actor:
    role: Role
    user_id: int | None = None
    canteen_id: int | None = None  # staff only

    @property
    def label(self) -> str:
        return "system" if self.role == Role.SYSTEM else f"{self.role.value}:{self.user_id}"


SYSTEM_ACTOR = Actor(role=Role.SYSTEM)


def validate_transition(current: OrderStatus, new: OrderStatus, actor: Actor) -> None:
    allowed_roles = TRANSITIONS.get((current, new))
    if allowed_roles is None:
        raise InvalidStatusTransitionError(f"An order that is {current.value} cannot become {new.value}.")
    if actor.role not in allowed_roles:
        raise ForbiddenError(f"A {actor.role.value} cannot change an order from {current.value} to {new.value}.")
    if (
        actor.role == Role.STUDENT
        and current == OrderStatus.CONFIRMED
        and not get_settings().student_can_cancel_confirmed
    ):
        raise ForbiddenError("Confirmed orders can only be cancelled by canteen staff.")


def transition(
    db: Session, order: Order, new_status: OrderStatus, actor: Actor,
    reason: str | None, inventory: InventoryClient,
) -> None:
    """Validate, apply inventory side-effects, update the order, write history. No commit here."""
    validate_transition(order.status, new_status, actor)
    previous, now = order.status, clock.utcnow()

    if new_status == OrderStatus.CONFIRMED:
        reservation_service.commit_for_order(inventory, order)
    elif new_status in (OrderStatus.CANCELLED, OrderStatus.REJECTED):
        reservation_service.release_for_order(inventory, order, "cancelled")
    elif new_status == OrderStatus.EXPIRED:
        reservation_service.release_for_order(inventory, order, "expired")

    order.status = new_status
    if new_status == OrderStatus.CONFIRMED:
        order.confirmed_at = now
    if new_status == OrderStatus.CANCELLED:
        order.cancelled_at = now
    order.status_history.append(OrderStatusHistory(
        previous_status=previous, new_status=new_status, changed_by=actor.label, reason=reason,
    ))
    db.flush()
