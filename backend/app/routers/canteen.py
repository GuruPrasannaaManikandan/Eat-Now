"""Campuses, canteens, opening hours, and canteen-owner dashboard endpoints."""

from collections import defaultdict
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.models import (
    Campus,
    Canteen,
    CanteenHours,
    DayOfWeek,
    FoodItem,
    StockStatus,
)
from app.schemas import (
    CampusCreate,
    CampusRead,
    CampusUpdate,
    CanteenCreate,
    CanteenDashboardRead,
    CanteenDetailRead,
    CanteenHoursRead,
    CanteenHoursUpsert,
    CanteenOpenStatus,
    CanteenRead,
    CanteenUpdate,
    CategoryBreakdownItem,
    LowStockAlertItem,
)
from app.services import (
    evaluate_canteen_open_status,
    evaluate_food_availability,
    generate_id,
)

router = APIRouter(tags=["Campuses & Canteens"])

DAY_ORDER = {day.value: idx for idx, day in enumerate(DayOfWeek)}


def _serialize_canteen(canteen: Canteen, at_time: datetime | None = None) -> CanteenRead:
    open_status = evaluate_canteen_open_status(canteen, canteen.hours, at_time=at_time)
    return CanteenRead(
        canteen_id=canteen.canteen_id,
        campus_id=canteen.campus_id,
        campus_name=canteen.campus.campus_name if canteen.campus else None,
        canteen_name=canteen.canteen_name,
        location=canteen.location,
        contact_number=canteen.contact_number,
        is_active=canteen.is_active,
        is_open_now=open_status.is_open_now,
        hours_reason=open_status.status_reason,
        today_hours=open_status.today_hours,
        created_at=canteen.created_at,
        updated_at=canteen.updated_at,
    )


def _get_canteen_with_relations_or_404(db: Session, canteen_id: str) -> Canteen:
    stmt = (
        select(Canteen)
        .options(joinedload(Canteen.campus), joinedload(Canteen.hours))
        .where(Canteen.canteen_id == canteen_id)
    )
    canteen = db.execute(stmt).unique().scalar_one_or_none()
    if canteen is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Canteen '{canteen_id}' not found",
        )
    return canteen


# ---------------------------------------------------------------------------
# Campuses
# ---------------------------------------------------------------------------

@router.get("/campuses", response_model=list[CampusRead])
def list_campuses(
    is_active: bool | None = Query(default=None),
    city: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> list[Campus]:
    stmt = select(Campus)
    if is_active is not None:
        stmt = stmt.where(Campus.is_active == is_active)
    if city:
        stmt = stmt.where(Campus.city.ilike(f"%{city.strip()}%"))
    stmt = stmt.order_by(Campus.campus_id)
    return list(db.execute(stmt).scalars().all())


@router.post("/campuses", response_model=CampusRead, status_code=status.HTTP_201_CREATED)
def create_campus(payload: CampusCreate, db: Session = Depends(get_db)) -> Campus:
    campus = Campus(
        campus_id=payload.campus_id or generate_id("CAMP"),
        campus_name=payload.campus_name.strip(),
        address=payload.address.strip(),
        city=payload.city.strip(),
        state=payload.state.strip(),
        is_active=payload.is_active,
    )
    db.add(campus)
    try:
        db.commit()
        db.refresh(campus)
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Campus '{campus.campus_id}' already exists or violates constraints",
        ) from exc
    return campus


@router.get("/campuses/{campus_id}", response_model=CampusRead)
def get_campus(campus_id: str, db: Session = Depends(get_db)) -> Campus:
    campus = db.get(Campus, campus_id)
    if campus is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Campus '{campus_id}' not found",
        )
    return campus


@router.patch("/campuses/{campus_id}", response_model=CampusRead)
def update_campus(
    campus_id: str,
    payload: CampusUpdate,
    db: Session = Depends(get_db),
) -> Campus:
    campus = db.get(Campus, campus_id)
    if campus is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Campus '{campus_id}' not found",
        )
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(campus, field, value.strip() if isinstance(value, str) else value)
    db.commit()
    db.refresh(campus)
    return campus


# ---------------------------------------------------------------------------
# Canteens
# ---------------------------------------------------------------------------

@router.get("/canteens", response_model=list[CanteenRead])
def list_canteens(
    campus_id: str | None = Query(default=None),
    is_active: bool | None = Query(default=None),
    open_now: bool | None = Query(default=None),
    at_time: datetime | None = Query(
        default=None,
        description="Optional ISO-8601 timestamp to evaluate opening hours against.",
    ),
    db: Session = Depends(get_db),
) -> list[CanteenRead]:
    stmt = (
        select(Canteen)
        .options(joinedload(Canteen.campus), joinedload(Canteen.hours))
        .order_by(Canteen.canteen_id)
    )
    if campus_id:
        stmt = stmt.where(Canteen.campus_id == campus_id)
    if is_active is not None:
        stmt = stmt.where(Canteen.is_active == is_active)

    canteens = db.execute(stmt).unique().scalars().all()
    results = [_serialize_canteen(c, at_time=at_time) for c in canteens]
    if open_now is not None:
        results = [r for r in results if r.is_open_now == open_now]
    return results


@router.post("/canteens", response_model=CanteenRead, status_code=status.HTTP_201_CREATED)
def create_canteen(payload: CanteenCreate, db: Session = Depends(get_db)) -> CanteenRead:
    campus = db.get(Campus, payload.campus_id)
    if campus is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Campus '{payload.campus_id}' not found",
        )
    canteen = Canteen(
        canteen_id=payload.canteen_id or generate_id("CAN"),
        campus_id=payload.campus_id,
        canteen_name=payload.canteen_name.strip(),
        location=payload.location.strip(),
        contact_number=payload.contact_number.strip(),
        is_active=payload.is_active,
    )
    db.add(canteen)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Canteen ID or canteen name within this campus already exists",
        ) from exc
    return _serialize_canteen(_get_canteen_with_relations_or_404(db, canteen.canteen_id))


@router.get("/canteens/{canteen_id}", response_model=CanteenDetailRead)
def get_canteen(
    canteen_id: str,
    at_time: datetime | None = Query(default=None),
    db: Session = Depends(get_db),
) -> CanteenDetailRead:
    canteen = _get_canteen_with_relations_or_404(db, canteen_id)
    base = _serialize_canteen(canteen, at_time=at_time)
    sorted_hours = sorted(canteen.hours, key=lambda h: DAY_ORDER.get(h.day_of_week, 99))
    return CanteenDetailRead(
        **base.model_dump(),
        hours=[CanteenHoursRead.model_validate(h) for h in sorted_hours],
    )


@router.patch("/canteens/{canteen_id}", response_model=CanteenRead)
def update_canteen(
    canteen_id: str,
    payload: CanteenUpdate,
    db: Session = Depends(get_db),
) -> CanteenRead:
    canteen = _get_canteen_with_relations_or_404(db, canteen_id)
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(canteen, field, value.strip() if isinstance(value, str) else value)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Canteen update violates unique constraints",
        ) from exc
    return _serialize_canteen(_get_canteen_with_relations_or_404(db, canteen_id))


@router.get("/canteens/{canteen_id}/status", response_model=CanteenOpenStatus)
def get_canteen_status(
    canteen_id: str,
    at_time: datetime | None = Query(default=None),
    db: Session = Depends(get_db),
) -> CanteenOpenStatus:
    canteen = _get_canteen_with_relations_or_404(db, canteen_id)
    return evaluate_canteen_open_status(canteen, canteen.hours, at_time=at_time)


# ---------------------------------------------------------------------------
# Opening Hours
# ---------------------------------------------------------------------------

@router.get("/canteens/{canteen_id}/hours", response_model=list[CanteenHoursRead])
def get_canteen_hours(canteen_id: str, db: Session = Depends(get_db)) -> list[CanteenHours]:
    canteen = _get_canteen_with_relations_or_404(db, canteen_id)
    return sorted(canteen.hours, key=lambda h: DAY_ORDER.get(h.day_of_week, 99))


@router.put("/canteens/{canteen_id}/hours", response_model=list[CanteenHoursRead])
def upsert_canteen_hours_bulk(
    canteen_id: str,
    payload: list[CanteenHoursUpsert],
    db: Session = Depends(get_db),
) -> list[CanteenHours]:
    canteen = _get_canteen_with_relations_or_404(db, canteen_id)
    seen_days: set[str] = set()
    for entry in payload:
        day_str = entry.day_of_week.value
        if day_str in seen_days:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Duplicate day_of_week '{day_str}' in payload",
            )
        seen_days.add(day_str)

    existing_by_day = {h.day_of_week: h for h in canteen.hours}
    for entry in payload:
        day_str = entry.day_of_week.value
        if day_str in existing_by_day:
            row = existing_by_day[day_str]
            row.opening_time = entry.opening_time
            row.closing_time = entry.closing_time
            row.is_closed = entry.is_closed
        else:
            db.add(
                CanteenHours(
                    hours_id=entry.hours_id or generate_id("HRS"),
                    canteen_id=canteen_id,
                    day_of_week=day_str,
                    opening_time=entry.opening_time,
                    closing_time=entry.closing_time,
                    is_closed=entry.is_closed,
                )
            )
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Opening hours conflict with existing records",
        ) from exc

    refreshed = _get_canteen_with_relations_or_404(db, canteen_id)
    return sorted(refreshed.hours, key=lambda h: DAY_ORDER.get(h.day_of_week, 99))


@router.put("/canteens/{canteen_id}/hours/{day_of_week}", response_model=CanteenHoursRead)
def upsert_canteen_day_hours(
    canteen_id: str,
    day_of_week: DayOfWeek,
    payload: CanteenHoursUpsert,
    db: Session = Depends(get_db),
) -> CanteenHours:
    if payload.day_of_week != day_of_week:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Path day_of_week must match payload day_of_week",
        )
    canteen = _get_canteen_with_relations_or_404(db, canteen_id)
    row = next((h for h in canteen.hours if h.day_of_week == day_of_week.value), None)
    if row is None:
        row = CanteenHours(
            hours_id=payload.hours_id or generate_id("HRS"),
            canteen_id=canteen_id,
            day_of_week=day_of_week.value,
            opening_time=payload.opening_time,
            closing_time=payload.closing_time,
            is_closed=payload.is_closed,
        )
        db.add(row)
    else:
        row.opening_time = payload.opening_time
        row.closing_time = payload.closing_time
        row.is_closed = payload.is_closed

    db.commit()
    db.refresh(row)
    return row


# ---------------------------------------------------------------------------
# Canteen-Owner Dashboard
# ---------------------------------------------------------------------------

@router.get("/canteens/{canteen_id}/dashboard", response_model=CanteenDashboardRead)
def get_canteen_owner_dashboard(
    canteen_id: str,
    at_time: datetime | None = Query(default=None),
    enforce_hours: bool = Query(
        default=False,
        description="If true, counts orderable_items as requiring canteen to be open right now.",
    ),
    db: Session = Depends(get_db),
) -> CanteenDashboardRead:
    canteen = _get_canteen_with_relations_or_404(db, canteen_id)
    open_status = evaluate_canteen_open_status(canteen, canteen.hours, at_time=at_time)

    foods = (
        db.execute(
            select(FoodItem)
            .options(
                joinedload(FoodItem.category),
                joinedload(FoodItem.inventory),
                joinedload(FoodItem.canteen).joinedload(Canteen.campus),
            )
            .where(FoodItem.canteen_id == canteen_id)
            .order_by(FoodItem.food_id)
        )
        .unique()
        .scalars()
        .all()
    )

    in_stock_count = 0
    low_stock_count = 0
    out_of_stock_count = 0
    orderable_items = 0
    manually_disabled_items = 0
    total_units = 0
    alerts: list[LowStockAlertItem] = []

    cat_stats: dict[str, dict] = defaultdict(
        lambda: {
            "category_name": "",
            "total_items": 0,
            "available_items": 0,
            "out_of_stock_items": 0,
            "total_units": 0,
        }
    )

    for food in foods:
        inv = food.inventory
        qty = inv.quantity_available if inv else 0
        threshold = inv.low_stock_threshold if inv else 0
        s_status = StockStatus(inv.stock_status) if inv else StockStatus.OUT_OF_STOCK
        total_units += qty

        is_orderable, _reason = evaluate_food_availability(
            food, open_status=open_status, enforce_hours=enforce_hours
        )
        if is_orderable:
            orderable_items += 1
        if not food.is_available:
            manually_disabled_items += 1

        if s_status == StockStatus.IN_STOCK:
            in_stock_count += 1
        elif s_status == StockStatus.LOW_STOCK:
            low_stock_count += 1
            alerts.append(
                LowStockAlertItem(
                    food_id=food.food_id,
                    food_name=food.food_name,
                    category_name=food.category.category_name,
                    quantity_available=qty,
                    low_stock_threshold=threshold,
                    stock_status=s_status,
                    last_updated=inv.last_updated if inv else food.updated_at,
                )
            )
        else:
            out_of_stock_count += 1
            alerts.append(
                LowStockAlertItem(
                    food_id=food.food_id,
                    food_name=food.food_name,
                    category_name=food.category.category_name,
                    quantity_available=qty,
                    low_stock_threshold=threshold,
                    stock_status=s_status,
                    last_updated=inv.last_updated if inv else food.updated_at,
                )
            )

        bucket = cat_stats[food.category_id]
        bucket["category_name"] = food.category.category_name
        bucket["total_items"] += 1
        if is_orderable:
            bucket["available_items"] += 1
        if s_status == StockStatus.OUT_OF_STOCK:
            bucket["out_of_stock_items"] += 1
        bucket["total_units"] += qty

    alerts.sort(key=lambda a: (0 if a.stock_status == StockStatus.OUT_OF_STOCK else 1, a.quantity_available))
    breakdown = [
        CategoryBreakdownItem(category_id=cat_id, **vals)
        for cat_id, vals in sorted(cat_stats.items())
    ]

    return CanteenDashboardRead(
        canteen_id=canteen.canteen_id,
        canteen_name=canteen.canteen_name,
        campus_id=canteen.campus_id,
        campus_name=canteen.campus.campus_name,
        is_active=canteen.is_active,
        is_open_now=open_status.is_open_now,
        hours_reason=open_status.status_reason,
        today_hours=open_status.today_hours,
        total_food_items=len(foods),
        orderable_items=orderable_items,
        manually_disabled_items=manually_disabled_items,
        in_stock_count=in_stock_count,
        low_stock_count=low_stock_count,
        out_of_stock_count=out_of_stock_count,
        total_units_in_stock=total_units,
        low_stock_alerts=alerts,
        category_breakdown=breakdown,
        generated_at=datetime.now(timezone.utc),
    )
