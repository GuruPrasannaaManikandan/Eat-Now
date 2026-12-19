"""Inventory and concurrency-safe stock management endpoints."""

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.models import Canteen, FoodItem, Inventory, StockStatus
from app.schemas import (
    InventoryAdjustRequest,
    InventoryDetailRead,
    InventoryRead,
    InventorySetRequest,
    StockBatchDeductRequest,
    StockBatchReleaseRequest,
    StockBatchResult,
)
from app.services import (
    adjust_inventory_atomic,
    batch_adjust_inventory_atomic,
    evaluate_canteen_open_status,
    evaluate_food_availability,
    set_inventory_quantity,
)

router = APIRouter(prefix="/inventory", tags=["Inventory & Stock Management"])


def _serialize_inventory_detail(
    inv: Inventory,
    at_time: datetime | None = None,
    enforce_hours: bool = True,
) -> InventoryDetailRead:
    food = inv.food_item
    canteen = food.canteen
    open_status = evaluate_canteen_open_status(canteen, canteen.hours, at_time=at_time)
    is_orderable, reason = evaluate_food_availability(
        food, open_status=open_status, enforce_hours=enforce_hours
    )
    return InventoryDetailRead(
        inventory_id=inv.inventory_id,
        food_id=inv.food_id,
        quantity_available=inv.quantity_available,
        low_stock_threshold=inv.low_stock_threshold,
        stock_status=StockStatus(inv.stock_status),
        version=inv.version,
        last_updated=inv.last_updated,
        food_name=food.food_name,
        canteen_id=canteen.canteen_id,
        canteen_name=canteen.canteen_name,
        category_id=food.category_id,
        is_available=food.is_available,
        is_orderable=is_orderable,
        availability_reason=reason,
    )


def _inventory_query():
    return (
        select(Inventory)
        .join(FoodItem, Inventory.food_id == FoodItem.food_id)
        .join(Canteen, FoodItem.canteen_id == Canteen.canteen_id)
        .options(
            joinedload(Inventory.food_item)
            .joinedload(FoodItem.canteen)
            .joinedload(Canteen.campus),
            joinedload(Inventory.food_item)
            .joinedload(FoodItem.canteen)
            .joinedload(Canteen.hours),
        )
    )


@router.get("", response_model=list[InventoryDetailRead])
def list_inventory(
    campus_id: str | None = Query(default=None),
    canteen_id: str | None = Query(default=None),
    stock_status: StockStatus | None = Query(default=None),
    low_stock_only: bool = Query(default=False),
    out_of_stock_only: bool = Query(default=False),
    enforce_hours: bool = Query(default=True),
    at_time: datetime | None = Query(default=None),
    db: Session = Depends(get_db),
) -> list[InventoryDetailRead]:
    stmt = _inventory_query()
    if campus_id:
        stmt = stmt.where(Canteen.campus_id == campus_id)
    if canteen_id:
        stmt = stmt.where(FoodItem.canteen_id == canteen_id)
    if stock_status is not None:
        stmt = stmt.where(Inventory.stock_status == stock_status.value)
    elif out_of_stock_only:
        stmt = stmt.where(Inventory.stock_status == StockStatus.OUT_OF_STOCK.value)
    elif low_stock_only:
        stmt = stmt.where(Inventory.stock_status == StockStatus.LOW_STOCK.value)

    stmt = stmt.order_by(Inventory.food_id)
    rows = db.execute(stmt).unique().scalars().all()
    return [
        _serialize_inventory_detail(row, at_time=at_time, enforce_hours=enforce_hours)
        for row in rows
    ]


@router.get("/alerts", response_model=list[InventoryDetailRead])
def list_stock_alerts(
    campus_id: str | None = Query(default=None),
    canteen_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> list[InventoryDetailRead]:
    """List all LOW_STOCK and OUT_OF_STOCK items for canteen owner dashboards."""
    stmt = _inventory_query().where(
        Inventory.stock_status.in_(
            [StockStatus.LOW_STOCK.value, StockStatus.OUT_OF_STOCK.value]
        )
    )
    if campus_id:
        stmt = stmt.where(Canteen.campus_id == campus_id)
    if canteen_id:
        stmt = stmt.where(FoodItem.canteen_id == canteen_id)
    stmt = stmt.order_by(Inventory.quantity_available, Inventory.food_id)
    rows = db.execute(stmt).unique().scalars().all()
    return [_serialize_inventory_detail(row, enforce_hours=False) for row in rows]


@router.get("/{food_id}", response_model=InventoryDetailRead)
def get_inventory_by_food(
    food_id: str,
    enforce_hours: bool = Query(default=True),
    at_time: datetime | None = Query(default=None),
    db: Session = Depends(get_db),
) -> InventoryDetailRead:
    stmt = _inventory_query().where(Inventory.food_id == food_id)
    inv = db.execute(stmt).unique().scalar_one_or_none()
    if inv is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Inventory record for food_id '{food_id}' not found",
        )
    return _serialize_inventory_detail(inv, at_time=at_time, enforce_hours=enforce_hours)


@router.put("/{food_id}", response_model=InventoryRead)
def set_stock_level(
    food_id: str,
    payload: InventorySetRequest,
    db: Session = Depends(get_db),
) -> Inventory:
    """Set exact stock quantity and optional low-stock threshold (owner dashboard)."""
    return set_inventory_quantity(
        db=db,
        food_id=food_id,
        quantity_available=payload.quantity_available,
        low_stock_threshold=payload.low_stock_threshold,
        expected_version=payload.expected_version,
    )


@router.patch("/{food_id}/adjust", response_model=InventoryRead)
def adjust_stock_level(
    food_id: str,
    payload: InventoryAdjustRequest,
    db: Session = Depends(get_db),
) -> Inventory:
    """Atomically increment (restock) or decrement (deduct) a single item's stock."""
    return adjust_inventory_atomic(db=db, food_id=food_id, delta=payload.delta)


@router.post("/batch-deduct", response_model=StockBatchResult)
def batch_deduct_stock(
    payload: StockBatchDeductRequest,
    db: Session = Depends(get_db),
) -> StockBatchResult:
    """Atomic multi-item deduction endpoint for Order Management integration.

    Does not create orders; guarantees deadlock-safe row locking and all-or-nothing
    stock deduction strictly inside PostgreSQL.
    """
    updated = batch_adjust_inventory_atomic(db=db, items=payload.items, sign=-1)
    return StockBatchResult(
        success=True,
        updated_items=[InventoryRead.model_validate(item) for item in updated],
    )


@router.post("/batch-release", response_model=StockBatchResult)
def batch_release_stock(
    payload: StockBatchReleaseRequest,
    db: Session = Depends(get_db),
) -> StockBatchResult:
    """Atomic multi-item release/restock endpoint for cancelled or failed orders."""
    updated = batch_adjust_inventory_atomic(db=db, items=payload.items, sign=1)
    return StockBatchResult(
        success=True,
        updated_items=[InventoryRead.model_validate(item) for item in updated],
    )
