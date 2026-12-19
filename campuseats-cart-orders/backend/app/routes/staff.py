from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.dependencies import CurrentUser, require_staff
from app.database.connection import get_db
from app.integrations.contracts import InventoryClient
from app.integrations.providers import get_inventory_client
from app.models import Role
from app.schemas.common import ErrorResponse
from app.schemas.order import OrderOut, StaffStatusUpdateRequest
from app.services import order_service
from app.services.order_status_service import Actor

router = APIRouter(prefix="/api/staff", tags=["Staff"], responses={401: {"model": ErrorResponse}})


@router.patch(
    "/orders/{order_id}/status", response_model=OrderOut,
    summary="Move an order through its lifecycle (accept, reject, preparing, ready, completed)",
)
def update_status(
    order_id: int, body: StaffStatusUpdateRequest,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[CurrentUser, Depends(require_staff)],
    inventory: Annotated[InventoryClient, Depends(get_inventory_client)],
) -> OrderOut:
    actor = Actor(role=Role.STAFF, user_id=user.id, canteen_id=user.canteen_id)
    order = order_service.staff_change_status(db, order_id, actor, body.status, body.reason, inventory)
    return OrderOut.model_validate(order)
