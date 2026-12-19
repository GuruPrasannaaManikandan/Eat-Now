from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.dependencies import CurrentUser, require_student
from app.database.connection import get_db
from app.integrations.contracts import MenuClient
from app.integrations.providers import get_menu_client
from app.schemas.cart import AddCartItemRequest, CartOut, UpdateCartItemRequest
from app.schemas.common import ErrorResponse
from app.services import cart_service

router = APIRouter(prefix="/api/cart", tags=["Cart"], responses={401: {"model": ErrorResponse}})

Db = Annotated[Session, Depends(get_db)]
Student = Annotated[CurrentUser, Depends(require_student)]
Menu = Annotated[MenuClient, Depends(get_menu_client)]


@router.post("", response_model=CartOut, summary="Create (or fetch) my active cart")
def create_or_get_cart(db: Db, user: Student, menu: Menu) -> CartOut:
    return cart_service.get_cart(db, user.id, menu)


@router.get("", response_model=CartOut, summary="View my cart with live prices")
def view_cart(db: Db, user: Student, menu: Menu) -> CartOut:
    return cart_service.get_cart(db, user.id, menu)


@router.post("/items", response_model=CartOut, status_code=201, summary="Add an item (adds to existing quantity)")
def add_item(body: AddCartItemRequest, db: Db, user: Student, menu: Menu) -> CartOut:
    return cart_service.add_item(db, user.id, body.food_item_id, body.quantity, menu)


@router.patch("/items/{item_id}", response_model=CartOut, summary="Set quantity (`quantity`) or change it (`delta`)")
def update_item(item_id: int, body: UpdateCartItemRequest, db: Db, user: Student, menu: Menu) -> CartOut:
    return cart_service.update_item(db, user.id, item_id, menu, quantity=body.quantity, delta=body.delta)


@router.delete("/items/{item_id}", response_model=CartOut, summary="Remove one item")
def remove_item(item_id: int, db: Db, user: Student, menu: Menu) -> CartOut:
    return cart_service.remove_item(db, user.id, item_id, menu)


@router.delete("/items", response_model=CartOut, summary="Clear the cart")
def clear_cart(db: Db, user: Student, menu: Menu) -> CartOut:
    return cart_service.clear_cart(db, user.id, menu)
