"""Domain services for availability computation, opening hours, and atomic stock updates.

Key guarantees:
1. Effective food availability is ALWAYS derived from PostgreSQL state
   (campus.is_active, canteen.is_active, food_item.is_available,
   inventory.quantity_available > 0, and canteen opening hours).
2. stock_status is ALWAYS computed server-side inside the DB transaction.
3. Stock deductions use row-level locking (SELECT ... FOR UPDATE on PostgreSQL)
   combined with an atomic conditional SQL UPDATE (quantity_available >= qty)
   so concurrent requests can never oversell or drive stock negative.
4. Multi-item batch deductions acquire locks in sorted food_id order to avoid deadlocks.
"""

from datetime import datetime, timezone
from uuid import uuid4
from zoneinfo import ZoneInfo

from fastapi import HTTPException, status
from sqlalchemy import select, update
from sqlalchemy.orm import Session, joinedload

from app.database import CAMPUS_TIMEZONE
from app.models import (
    Campus,
    Canteen,
    CanteenHours,
    FoodCategory,
    FoodItem,
    Inventory,
    StockStatus,
    utc_now,
)
from app.schemas import (
    CanteenHoursRead,
    CanteenOpenStatus,
    FoodAvailabilityCheck,
    FoodItemRead,
    StockReservationItem,
)


def generate_id(prefix: str) -> str:
    """Generate a compact collision-resistant ID fitting String(32)."""
    return f"{prefix}{uuid4().hex[:10].upper()}"


def compute_stock_status(quantity_available: int, low_stock_threshold: int) -> StockStatus:
    if quantity_available <= 0:
        return StockStatus.OUT_OF_STOCK
    if quantity_available <= low_stock_threshold:
        return StockStatus.LOW_STOCK
    return StockStatus.IN_STOCK


def get_campus_now(at_time: datetime | None = None) -> datetime:
    tz = ZoneInfo(CAMPUS_TIMEZONE)
    if at_time is None:
        return datetime.now(tz)
    if at_time.tzinfo is None:
        return at_time.replace(tzinfo=tz)
    return at_time.astimezone(tz)


def evaluate_canteen_open_status(
    canteen: Canteen,
    hours_list: list[CanteenHours],
    at_time: datetime | None = None,
) -> CanteenOpenStatus:
    """Evaluate whether a canteen is currently open strictly from DB records."""
    local_now = get_campus_now(at_time)
    day_name = local_now.strftime("%A").upper()
    current_hhmm = local_now.strftime("%H:%M")

    today_row = next((h for h in hours_list if h.day_of_week == day_name), None)
    today_read = CanteenHoursRead.model_validate(today_row) if today_row else None

    campus_active = canteen.campus.is_active if canteen.campus else True
    if not campus_active:
        return CanteenOpenStatus(
            canteen_id=canteen.canteen_id,
            is_open_now=False,
            status_reason="CAMPUS_INACTIVE",
            evaluated_at=local_now,
            timezone=CAMPUS_TIMEZONE,
            today_hours=today_read,
        )
    if not canteen.is_active:
        return CanteenOpenStatus(
            canteen_id=canteen.canteen_id,
            is_open_now=False,
            status_reason="CANTEEN_INACTIVE",
            evaluated_at=local_now,
            timezone=CAMPUS_TIMEZONE,
            today_hours=today_read,
        )
    if today_row is None:
        return CanteenOpenStatus(
            canteen_id=canteen.canteen_id,
            is_open_now=False,
            status_reason="HOURS_NOT_CONFIGURED",
            evaluated_at=local_now,
            timezone=CAMPUS_TIMEZONE,
            today_hours=None,
        )
    if today_row.is_closed or not today_row.opening_time or not today_row.closing_time:
        return CanteenOpenStatus(
            canteen_id=canteen.canteen_id,
            is_open_now=False,
            status_reason="CLOSED_TODAY",
            evaluated_at=local_now,
            timezone=CAMPUS_TIMEZONE,
            today_hours=today_read,
        )
    if today_row.opening_time <= current_hhmm < today_row.closing_time:
        return CanteenOpenStatus(
            canteen_id=canteen.canteen_id,
            is_open_now=True,
            status_reason="OPEN",
            evaluated_at=local_now,
            timezone=CAMPUS_TIMEZONE,
            today_hours=today_read,
        )
    return CanteenOpenStatus(
        canteen_id=canteen.canteen_id,
        is_open_now=False,
        status_reason="OUTSIDE_OPERATING_HOURS",
        evaluated_at=local_now,
        timezone=CAMPUS_TIMEZONE,
        today_hours=today_read,
    )


def evaluate_food_availability(
    food: FoodItem,
    open_status: CanteenOpenStatus,
    enforce_hours: bool = True,
) -> tuple[bool, str]:
    """Compute authoritative orderability and reason from PostgreSQL state."""
    inv = food.inventory
    qty = inv.quantity_available if inv else 0

    if food.canteen and food.canteen.campus and not food.canteen.campus.is_active:
        return False, "CAMPUS_INACTIVE"
    if food.canteen and not food.canteen.is_active:
        return False, "CANTEEN_INACTIVE"
    if not food.is_available:
        return False, "MANUALLY_UNAVAILABLE"
    if inv is None or qty <= 0:
        return False, "OUT_OF_STOCK"
    if enforce_hours and not open_status.is_open_now:
        return False, open_status.status_reason
    return True, "AVAILABLE"


def serialize_food_item(
    food: FoodItem,
    at_time: datetime | None = None,
    enforce_hours: bool = True,
) -> FoodItemRead:
    canteen = food.canteen
    campus = canteen.campus
    category = food.category
    inv = food.inventory

    open_status = evaluate_canteen_open_status(canteen, canteen.hours, at_time=at_time)
    is_orderable, reason = evaluate_food_availability(
        food, open_status=open_status, enforce_hours=enforce_hours
    )

    qty = inv.quantity_available if inv else 0
    threshold = inv.low_stock_threshold if inv else 0
    stock_status = (
        StockStatus(inv.stock_status)
        if inv
        else StockStatus.OUT_OF_STOCK
    )

    return FoodItemRead(
        food_id=food.food_id,
        canteen_id=food.canteen_id,
        canteen_name=canteen.canteen_name,
        campus_id=campus.campus_id,
        campus_name=campus.campus_name,
        category_id=food.category_id,
        category_name=category.category_name,
        food_name=food.food_name,
        description=food.description,
        image_url=food.image_url,
        price=food.price,
        is_available=food.is_available,
        is_vegetarian=food.is_vegetarian,
        quantity_available=qty,
        low_stock_threshold=threshold,
        stock_status=stock_status,
        inventory_version=inv.version if inv else 0,
        is_canteen_open=open_status.is_open_now,
        is_orderable=is_orderable,
        availability_reason=reason,
        last_updated=inv.last_updated if inv else None,
        created_at=food.created_at,
        updated_at=food.updated_at,
    )


def build_availability_check(
    food: FoodItem,
    at_time: datetime | None = None,
    enforce_hours: bool = True,
) -> FoodAvailabilityCheck:
    open_status = evaluate_canteen_open_status(food.canteen, food.canteen.hours, at_time=at_time)
    is_orderable, reason = evaluate_food_availability(
        food, open_status=open_status, enforce_hours=enforce_hours
    )
    inv = food.inventory
    return FoodAvailabilityCheck(
        food_id=food.food_id,
        canteen_id=food.canteen_id,
        is_available=food.is_available,
        quantity_available=inv.quantity_available if inv else 0,
        stock_status=StockStatus(inv.stock_status) if inv else StockStatus.OUT_OF_STOCK,
        is_canteen_open=open_status.is_open_now,
        is_orderable=is_orderable,
        availability_reason=reason,
        checked_at=datetime.now(timezone.utc),
    )


def load_food_item_or_404(db: Session, food_id: str) -> FoodItem:
    stmt = (
        select(FoodItem)
        .options(
            joinedload(FoodItem.canteen).joinedload(Canteen.campus),
            joinedload(FoodItem.canteen).joinedload(Canteen.hours),
            joinedload(FoodItem.category),
            joinedload(FoodItem.inventory),
        )
        .where(FoodItem.food_id == food_id)
    )
    food = db.execute(stmt).unique().scalar_one_or_none()
    if food is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Food item '{food_id}' not found",
        )
    return food


def _lock_inventory_stmt(food_id: str, dialect_name: str):
    stmt = select(Inventory).where(Inventory.food_id == food_id)
    # PostgreSQL / MySQL support row-level SELECT ... FOR UPDATE; SQLite ignores it.
    if dialect_name != "sqlite":
        stmt = stmt.with_for_update()
    return stmt


def set_inventory_quantity(
    db: Session,
    food_id: str,
    quantity_available: int,
    low_stock_threshold: int | None = None,
    expected_version: int | None = None,
) -> Inventory:
    """Safely overwrite stock level with optional optimistic version check."""
    dialect_name = db.get_bind().dialect.name
    inv = db.execute(_lock_inventory_stmt(food_id, dialect_name)).scalar_one_or_none()
    if inv is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Inventory record for food_id '{food_id}' not found",
        )
    if expected_version is not None and inv.version != expected_version:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Concurrent update detected for '{food_id}': "
                f"expected version {expected_version}, current version {inv.version}"
            ),
        )

    new_threshold = low_stock_threshold if low_stock_threshold is not None else inv.low_stock_threshold
    new_status = compute_stock_status(quantity_available, new_threshold).value
    now = utc_now()

    stmt = (
        update(Inventory)
        .where(
            Inventory.inventory_id == inv.inventory_id,
            Inventory.version == inv.version,
        )
        .values(
            quantity_available=quantity_available,
            low_stock_threshold=new_threshold,
            stock_status=new_status,
            version=Inventory.version + 1,
            last_updated=now,
        )
    )
    result = db.execute(stmt)
    if result.rowcount != 1:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Concurrent update conflict for '{food_id}'. Please retry.",
        )
    db.commit()
    db.expire_all()
    return db.execute(select(Inventory).where(Inventory.food_id == food_id)).scalar_one()


def adjust_inventory_atomic(
    db: Session,
    food_id: str,
    delta: int,
) -> Inventory:
    """Atomically add/subtract stock without race conditions or negative quantities."""
    dialect_name = db.get_bind().dialect.name
    now = utc_now()

    for _attempt in range(5):
        inv = db.execute(_lock_inventory_stmt(food_id, dialect_name)).scalar_one_or_none()
        if inv is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Inventory record for food_id '{food_id}' not found",
            )
        new_qty = inv.quantity_available + delta
        if new_qty < 0:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"Insufficient stock for '{food_id}': "
                    f"requested deduction {abs(delta)}, available {inv.quantity_available}"
                ),
            )
        new_status = compute_stock_status(new_qty, inv.low_stock_threshold).value

        # Conditional atomic UPDATE guards against concurrent writers even without row locks
        where_clauses = [
            Inventory.inventory_id == inv.inventory_id,
            Inventory.version == inv.version,
        ]
        if delta < 0:
            where_clauses.append(Inventory.quantity_available >= abs(delta))

        stmt = (
            update(Inventory)
            .where(*where_clauses)
            .values(
                quantity_available=Inventory.quantity_available + delta,
                stock_status=new_status,
                version=Inventory.version + 1,
                last_updated=now,
            )
        )
        result = db.execute(stmt)
        if result.rowcount == 1:
            db.commit()
            db.expire_all()
            return db.execute(select(Inventory).where(Inventory.food_id == food_id)).scalar_one()
        db.rollback()

    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail=f"High contention updating inventory for '{food_id}'. Please retry.",
    )


def batch_adjust_inventory_atomic(
    db: Session,
    items: list[StockReservationItem],
    sign: int,
) -> list[Inventory]:
    """Atomically deduct (sign=-1) or release (sign=+1) multiple items.

    Locks rows in deterministic sorted ``food_id`` order to prevent deadlocks.
    If any item fails validation or stock checks, the entire transaction rolls back.
    """
    if sign not in (-1, 1):
        raise ValueError("sign must be -1 (deduct) or +1 (release)")

    dialect_name = db.get_bind().dialect.name
    sorted_items = sorted(items, key=lambda item: item.food_id)
    now = utc_now()

    for _attempt in range(5):
        updated_ids: list[str] = []
        conflict = False
        try:
            for item in sorted_items:
                inv = db.execute(_lock_inventory_stmt(item.food_id, dialect_name)).scalar_one_or_none()
                if inv is None:
                    db.rollback()
                    raise HTTPException(
                        status_code=status.HTTP_404_NOT_FOUND,
                        detail=f"Inventory record for food_id '{item.food_id}' not found",
                    )

                if sign == -1:
                    food = db.execute(
                        select(FoodItem)
                        .options(joinedload(FoodItem.canteen).joinedload(Canteen.campus))
                        .where(FoodItem.food_id == item.food_id)
                    ).scalar_one()
                    if not food.canteen.campus.is_active:
                        db.rollback()
                        raise HTTPException(
                            status_code=status.HTTP_409_CONFLICT,
                            detail=f"Campus for '{item.food_id}' is inactive",
                        )
                    if not food.canteen.is_active:
                        db.rollback()
                        raise HTTPException(
                            status_code=status.HTTP_409_CONFLICT,
                            detail=f"Canteen for '{item.food_id}' is inactive",
                        )
                    if not food.is_available:
                        db.rollback()
                        raise HTTPException(
                            status_code=status.HTTP_409_CONFLICT,
                            detail=f"Food item '{item.food_id}' is currently unavailable",
                        )

                delta = sign * item.quantity
                new_qty = inv.quantity_available + delta
                if new_qty < 0:
                    db.rollback()
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail=(
                            f"Insufficient stock for '{item.food_id}': "
                            f"requested {item.quantity}, available {inv.quantity_available}"
                        ),
                    )
                new_status = compute_stock_status(new_qty, inv.low_stock_threshold).value
                where_clauses = [
                    Inventory.inventory_id == inv.inventory_id,
                    Inventory.version == inv.version,
                ]
                if delta < 0:
                    where_clauses.append(Inventory.quantity_available >= item.quantity)

                result = db.execute(
                    update(Inventory)
                    .where(*where_clauses)
                    .values(
                        quantity_available=Inventory.quantity_available + delta,
                        stock_status=new_status,
                        version=Inventory.version + 1,
                        last_updated=now,
                    )
                )
                if result.rowcount != 1:
                    db.rollback()
                    conflict = True
                    break
                updated_ids.append(inv.inventory_id)

            if conflict:
                continue

            db.commit()
            db.expire_all()
            rows = (
                db.execute(
                    select(Inventory)
                    .where(Inventory.inventory_id.in_(updated_ids))
                    .order_by(Inventory.food_id)
                )
                .scalars()
                .all()
            )
            return list(rows)
        except HTTPException:
            raise
        except Exception:
            db.rollback()
            raise

    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail="High contention during batch inventory update. Please retry.",
    )
