"""Food categories and food catalog endpoints (PostgreSQL-backed availability)."""

from datetime import datetime
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.models import (
    Canteen,
    FoodCategory,
    FoodItem,
    Inventory,
    StockStatus,
)
from app.schemas import (
    FoodAvailabilityCheck,
    FoodAvailabilityToggle,
    FoodCatalogPage,
    FoodCategoryCreate,
    FoodCategoryRead,
    FoodCategoryUpdate,
    FoodItemCreate,
    FoodItemRead,
    FoodItemUpdate,
)
from app.services import (
    build_availability_check,
    compute_stock_status,
    generate_id,
    load_food_item_or_404,
    serialize_food_item,
)

router = APIRouter(tags=["Food Catalog"])


# ---------------------------------------------------------------------------
# Food Categories
# ---------------------------------------------------------------------------

@router.get("/categories", response_model=list[FoodCategoryRead])
def list_categories(db: Session = Depends(get_db)) -> list[FoodCategory]:
    stmt = select(FoodCategory).order_by(FoodCategory.category_id)
    return list(db.execute(stmt).scalars().all())


@router.post("/categories", response_model=FoodCategoryRead, status_code=status.HTTP_201_CREATED)
def create_category(
    payload: FoodCategoryCreate,
    db: Session = Depends(get_db),
) -> FoodCategory:
    category = FoodCategory(
        category_id=payload.category_id or generate_id("CAT"),
        category_name=payload.category_name.strip(),
        description=payload.description.strip() if payload.description else None,
    )
    db.add(category)
    try:
        db.commit()
        db.refresh(category)
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Category ID or category_name already exists",
        ) from exc
    return category


@router.get("/categories/{category_id}", response_model=FoodCategoryRead)
def get_category(category_id: str, db: Session = Depends(get_db)) -> FoodCategory:
    category = db.get(FoodCategory, category_id)
    if category is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Category '{category_id}' not found",
        )
    return category


@router.patch("/categories/{category_id}", response_model=FoodCategoryRead)
def update_category(
    category_id: str,
    payload: FoodCategoryUpdate,
    db: Session = Depends(get_db),
) -> FoodCategory:
    category = db.get(FoodCategory, category_id)
    if category is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Category '{category_id}' not found",
        )
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(category, field, value.strip() if isinstance(value, str) else value)
    try:
        db.commit()
        db.refresh(category)
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Category name already exists",
        ) from exc
    return category


@router.delete("/categories/{category_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_category(category_id: str, db: Session = Depends(get_db)) -> Response:
    category = db.get(FoodCategory, category_id)
    if category is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Category '{category_id}' not found",
        )
    in_use = db.execute(
        select(func.count(FoodItem.food_id)).where(FoodItem.category_id == category_id)
    ).scalar_one()
    if in_use > 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot delete category '{category_id}': referenced by {in_use} food item(s)",
        )
    db.delete(category)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------------------
# Food Items
# ---------------------------------------------------------------------------

@router.get("/foods", response_model=FoodCatalogPage)
def list_food_items(
    campus_id: str | None = Query(default=None),
    canteen_id: str | None = Query(default=None),
    category_id: str | None = Query(default=None),
    is_vegetarian: bool | None = Query(default=None),
    is_available: bool | None = Query(default=None),
    stock_status: StockStatus | None = Query(default=None),
    in_stock_only: bool = Query(default=False),
    orderable_only: bool = Query(
        default=False,
        description="Return only items currently orderable per PostgreSQL state.",
    ),
    enforce_hours: bool = Query(
        default=True,
        description="Evaluate canteen opening hours when computing is_orderable.",
    ),
    search: str | None = Query(default=None, min_length=1, max_length=100),
    min_price: Decimal | None = Query(default=None, ge=0),
    max_price: Decimal | None = Query(default=None, ge=0),
    at_time: datetime | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> FoodCatalogPage:
    if min_price is not None and max_price is not None and min_price > max_price:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="min_price cannot be greater than max_price",
        )

    stmt = (
        select(FoodItem)
        .join(Canteen, FoodItem.canteen_id == Canteen.canteen_id)
        .outerjoin(Inventory, FoodItem.food_id == Inventory.food_id)
        .options(
            joinedload(FoodItem.canteen).joinedload(Canteen.campus),
            joinedload(FoodItem.canteen).joinedload(Canteen.hours),
            joinedload(FoodItem.category),
            joinedload(FoodItem.inventory),
        )
    )

    if campus_id:
        stmt = stmt.where(Canteen.campus_id == campus_id)
    if canteen_id:
        stmt = stmt.where(FoodItem.canteen_id == canteen_id)
    if category_id:
        stmt = stmt.where(FoodItem.category_id == category_id)
    if is_vegetarian is not None:
        stmt = stmt.where(FoodItem.is_vegetarian == is_vegetarian)
    if is_available is not None:
        stmt = stmt.where(FoodItem.is_available == is_available)
    if stock_status is not None:
        stmt = stmt.where(Inventory.stock_status == stock_status.value)
    if in_stock_only:
        stmt = stmt.where(Inventory.quantity_available > 0)
    if min_price is not None:
        stmt = stmt.where(FoodItem.price >= min_price)
    if max_price is not None:
        stmt = stmt.where(FoodItem.price <= max_price)
    if search:
        term = f"%{search.strip()}%"
        stmt = stmt.where(
            or_(
                FoodItem.food_name.ilike(term),
                FoodItem.description.ilike(term),
            )
        )

    stmt = stmt.order_by(FoodItem.food_id)
    rows = db.execute(stmt).unique().scalars().all()
    serialized = [
        serialize_food_item(food, at_time=at_time, enforce_hours=enforce_hours)
        for food in rows
    ]
    if orderable_only:
        serialized = [item for item in serialized if item.is_orderable]

    total = len(serialized)
    page_items = serialized[offset : offset + limit]
    return FoodCatalogPage(items=page_items, total=total, limit=limit, offset=offset)


@router.post("/foods", response_model=FoodItemRead, status_code=status.HTTP_201_CREATED)
def create_food_item(
    payload: FoodItemCreate,
    db: Session = Depends(get_db),
) -> FoodItemRead:
    if db.get(Canteen, payload.canteen_id) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Canteen '{payload.canteen_id}' not found",
        )
    if db.get(FoodCategory, payload.category_id) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Category '{payload.category_id}' not found",
        )

    food_id = payload.food_id or generate_id("FOOD")
    food = FoodItem(
        food_id=food_id,
        canteen_id=payload.canteen_id,
        category_id=payload.category_id,
        food_name=payload.food_name.strip(),
        description=payload.description.strip() if payload.description else None,
        image_url=payload.image_url,
        price=payload.price,
        is_available=payload.is_available,
        is_vegetarian=payload.is_vegetarian,
    )
    inv_status = compute_stock_status(payload.initial_quantity, payload.low_stock_threshold).value
    inventory = Inventory(
        inventory_id=generate_id("INV"),
        food_id=food_id,
        quantity_available=payload.initial_quantity,
        low_stock_threshold=payload.low_stock_threshold,
        stock_status=inv_status,
        version=1,
    )
    db.add(food)
    db.add(inventory)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Food item ID or food_name within this canteen already exists",
        ) from exc

    return serialize_food_item(load_food_item_or_404(db, food_id))


@router.get("/foods/{food_id}", response_model=FoodItemRead)
def get_food_item(
    food_id: str,
    at_time: datetime | None = Query(default=None),
    enforce_hours: bool = Query(default=True),
    db: Session = Depends(get_db),
) -> FoodItemRead:
    food = load_food_item_or_404(db, food_id)
    return serialize_food_item(food, at_time=at_time, enforce_hours=enforce_hours)


@router.get("/foods/{food_id}/availability", response_model=FoodAvailabilityCheck)
def check_food_availability(
    food_id: str,
    at_time: datetime | None = Query(default=None),
    enforce_hours: bool = Query(default=True),
    db: Session = Depends(get_db),
) -> FoodAvailabilityCheck:
    food = load_food_item_or_404(db, food_id)
    return build_availability_check(food, at_time=at_time, enforce_hours=enforce_hours)


@router.patch("/foods/{food_id}", response_model=FoodItemRead)
def update_food_item(
    food_id: str,
    payload: FoodItemUpdate,
    db: Session = Depends(get_db),
) -> FoodItemRead:
    food = load_food_item_or_404(db, food_id)
    updates = payload.model_dump(exclude_unset=True)
    if "category_id" in updates and updates["category_id"] is not None:
        if db.get(FoodCategory, updates["category_id"]) is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Category '{updates['category_id']}' not found",
            )
    for field, value in updates.items():
        setattr(food, field, value.strip() if isinstance(value, str) and field != "image_url" else value)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Update violates unique constraints for this canteen",
        ) from exc
    return serialize_food_item(load_food_item_or_404(db, food_id))


@router.patch("/foods/{food_id}/availability", response_model=FoodItemRead)
def toggle_food_availability(
    food_id: str,
    payload: FoodAvailabilityToggle,
    db: Session = Depends(get_db),
) -> FoodItemRead:
    food = load_food_item_or_404(db, food_id)
    food.is_available = payload.is_available
    db.commit()
    return serialize_food_item(load_food_item_or_404(db, food_id))


@router.delete("/foods/{food_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_food_item(food_id: str, db: Session = Depends(get_db)) -> Response:
    food = db.get(FoodItem, food_id)
    if food is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Food item '{food_id}' not found",
        )
    db.delete(food)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
