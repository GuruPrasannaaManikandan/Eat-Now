"""Cart logic. Cart operations never touch inventory; prices always come from the Menu."""
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import (
    CanteenMismatchError, CartItemNotFoundError, FoodItemNotFoundError,
    FoodItemUnavailableError, InvalidQuantityError,
)
from app.integrations.contracts import MenuClient, MenuItemInfo
from app.models import Cart, CartItem, CartStatus
from app.schemas.cart import CartItemOut, CartOut


def lock_or_create_active_cart(db: Session, student_id: int) -> Cart:
    """Return the student's active cart, creating it if needed, and lock its row.

    The row lock (SELECT ... FOR UPDATE) means two requests changing the same cart,
    or a checkout racing with an edit, are processed one after the other.
    """
    stmt = (
        select(Cart)
        .where(Cart.student_id == student_id, Cart.status == CartStatus.ACTIVE)
        .with_for_update()
    )
    cart = db.scalar(stmt)
    if cart is not None:
        return cart
    try:
        with db.begin_nested():  # savepoint: a failed insert doesn't kill the transaction
            cart = Cart(student_id=student_id, status=CartStatus.ACTIVE)
            db.add(cart)
            db.flush()
    except IntegrityError:  # another request created it at the same moment
        cart = db.scalar(stmt)
        if cart is None:
            raise
    return cart


def _check_orderable(info: MenuItemInfo | None) -> MenuItemInfo:
    if info is None:
        raise FoodItemNotFoundError()
    if not info.is_active or not info.is_available:
        raise FoodItemUnavailableError(f"'{info.name}' is currently unavailable.")
    return info


def _check_quantity(quantity: int) -> None:
    max_qty = get_settings().max_item_quantity
    if quantity < 1 or quantity > max_qty:
        raise InvalidQuantityError(f"Quantity must be between 1 and {max_qty}.")


def build_cart_out(cart: Cart, menu: MenuClient) -> CartOut:
    infos = menu.get_items({i.food_item_id for i in cart.items})
    out_items: list[CartItemOut] = []
    issues: list[str] = []
    subtotal = 0
    canteen_ids: set[int] = set()
    for item in cart.items:
        info = infos.get(item.food_item_id)
        if info is None:
            available, name, price, issue = False, "Unknown item", 0, "no longer on the menu"
        else:
            canteen_ids.add(info.canteen_id)
            available = info.is_active and info.is_available
            name, price = info.name, info.price_paise
            issue = None if available else "currently unavailable"
        line_total = price * item.quantity
        if available:
            subtotal += line_total
        else:
            issues.append(f"'{name}' is {issue}.")
        out_items.append(CartItemOut(
            id=item.id, food_item_id=item.food_item_id, name=name, unit_price_paise=price,
            quantity=item.quantity, line_total_paise=line_total, available=available, issue=issue,
        ))
    if len(canteen_ids) > 1:
        issues.append("Cart contains items from more than one canteen.")
    return CartOut(
        id=cart.id, status=cart.status.value,
        canteen_id=next(iter(canteen_ids)) if len(canteen_ids) == 1 else None,
        items=out_items, subtotal_paise=subtotal, total_paise=subtotal,
        is_checkout_ready=bool(out_items) and not issues, issues=issues,
    )


def get_cart(db: Session, student_id: int, menu: MenuClient) -> CartOut:
    cart = lock_or_create_active_cart(db, student_id)
    out = build_cart_out(cart, menu)
    db.commit()
    return out


def add_item(db: Session, student_id: int, food_item_id: int, quantity: int, menu: MenuClient) -> CartOut:
    cart = lock_or_create_active_cart(db, student_id)
    existing = next((i for i in cart.items if i.food_item_id == food_item_id), None)
    ids = {i.food_item_id for i in cart.items} | {food_item_id}
    infos = menu.get_items(ids)
    new_info = _check_orderable(infos.get(food_item_id))

    other_canteens = {
        infos[i.food_item_id].canteen_id for i in cart.items
        if i.food_item_id != food_item_id and i.food_item_id in infos
    }
    if other_canteens and other_canteens != {new_info.canteen_id}:
        raise CanteenMismatchError()

    new_quantity = quantity + (existing.quantity if existing else 0)  # duplicate adds accumulate
    _check_quantity(new_quantity)
    if existing:
        existing.quantity = new_quantity
    else:
        cart.items.append(CartItem(food_item_id=food_item_id, quantity=new_quantity))
    db.flush()
    out = build_cart_out(cart, menu)
    db.commit()
    return out


def _find_item(cart: Cart, item_id: int) -> CartItem:
    # Searching only inside the caller's own cart is what stops cross-user access.
    item = next((i for i in cart.items if i.id == item_id), None)
    if item is None:
        raise CartItemNotFoundError()
    return item


def update_item(
    db: Session, student_id: int, item_id: int, menu: MenuClient,
    quantity: int | None = None, delta: int | None = None,
) -> CartOut:
    cart = lock_or_create_active_cart(db, student_id)
    item = _find_item(cart, item_id)
    new_quantity = quantity if quantity is not None else item.quantity + (delta or 0)
    if new_quantity < 1:
        raise InvalidQuantityError("Quantity can't go below 1. Use DELETE to remove the item.")
    _check_quantity(new_quantity)
    if new_quantity > item.quantity:  # only re-check availability when asking for more
        _check_orderable(menu.get_items([item.food_item_id]).get(item.food_item_id))
    item.quantity = new_quantity
    db.flush()
    out = build_cart_out(cart, menu)
    db.commit()
    return out


def remove_item(db: Session, student_id: int, item_id: int, menu: MenuClient) -> CartOut:
    cart = lock_or_create_active_cart(db, student_id)
    cart.items.remove(_find_item(cart, item_id))
    db.flush()
    out = build_cart_out(cart, menu)
    db.commit()
    return out


def clear_cart(db: Session, student_id: int, menu: MenuClient) -> CartOut:
    cart = lock_or_create_active_cart(db, student_id)
    cart.items.clear()
    db.flush()
    out = build_cart_out(cart, menu)
    db.commit()
    return out
