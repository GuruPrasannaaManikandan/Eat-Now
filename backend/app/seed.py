"""Idempotent database seeder loading the CampusEats AI reference dataset."""

from datetime import datetime
from decimal import Decimal
import json
from pathlib import Path

from sqlalchemy.orm import Session

from app.database import Base, SessionLocal, engine
from app.models import (
    Campus,
    Canteen,
    CanteenHours,
    FoodCategory,
    FoodItem,
    Inventory,
)
from app.services import compute_stock_status

DEFAULT_SEED_PATH = Path(__file__).resolve().parent / "seed_data.json"


def load_seed_payload(seed_path: Path = DEFAULT_SEED_PATH) -> dict:
    with seed_path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def seed_database(db: Session, seed_path: Path = DEFAULT_SEED_PATH) -> dict[str, int]:
    """Upsert/insert missing seed records safely (safe to re-run repeatedly)."""
    data = load_seed_payload(seed_path)
    counts = {
        "campuses": 0,
        "canteens": 0,
        "food_categories": 0,
        "food_items": 0,
        "inventory": 0,
        "canteen_hours": 0,
    }

    for row in data.get("campuses", []):
        if db.get(Campus, row["campus_id"]) is None:
            db.add(Campus(**row))
            counts["campuses"] += 1
    db.flush()

    for row in data.get("canteens", []):
        if db.get(Canteen, row["canteen_id"]) is None:
            db.add(Canteen(**row))
            counts["canteens"] += 1
    db.flush()

    for row in data.get("food_categories", []):
        if db.get(FoodCategory, row["category_id"]) is None:
            db.add(FoodCategory(**row))
            counts["food_categories"] += 1
    db.flush()

    for row in data.get("food_items", []):
        if db.get(FoodItem, row["food_id"]) is None:
            item_data = dict(row)
            item_data["price"] = Decimal(str(item_data["price"]))
            db.add(FoodItem(**item_data))
            counts["food_items"] += 1
    db.flush()

    for row in data.get("inventory", []):
        if db.get(Inventory, row["inventory_id"]) is None:
            inv_data = dict(row)
            inv_data["last_updated"] = datetime.fromisoformat(inv_data["last_updated"])
            # Always derive stock_status authoritatively server-side
            inv_data["stock_status"] = compute_stock_status(
                inv_data["quantity_available"],
                inv_data["low_stock_threshold"],
            ).value
            db.add(Inventory(**inv_data))
            counts["inventory"] += 1
    db.flush()

    for row in data.get("canteen_hours", []):
        if db.get(CanteenHours, row["hours_id"]) is None:
            db.add(CanteenHours(**row))
            counts["canteen_hours"] += 1

    db.commit()
    return counts


def main() -> None:
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        inserted = seed_database(db)
        print(f"Seed complete (inserted rows): {inserted}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
