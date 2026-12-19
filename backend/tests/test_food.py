"""Comprehensive tests for CampusEats AI Food Catalog & Inventory module.

Uses an isolated file-backed SQLite database by default (supporting multi-thread
concurrency tests), or a PostgreSQL database if ``TEST_DATABASE_URL`` is set.
"""

from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.database import Base, get_db
from app.main import app
from app.seed import seed_database

# Monday 2026-12-21 10:00 IST (within operating hours for all 3 canteens)
OPEN_TIME = "2026-12-21T10:00:00+05:30"
# Monday 2026-12-21 22:30 IST (after closing for all 3 canteens)
AFTER_HOURS = "2026-12-21T22:30:00+05:30"
# Sunday 2026-12-20 12:00 IST (all canteens closed on Sunday)
SUNDAY_TIME = "2026-12-20T12:00:00+05:30"


@pytest.fixture()
def test_env(tmp_path: Path):
    test_db_url = os.getenv("TEST_DATABASE_URL")
    if test_db_url:
        engine = create_engine(test_db_url, pool_pre_ping=True, future=True)
    else:
        db_file = tmp_path / "test_campuseats.db"
        engine = create_engine(
            f"sqlite:///{db_file}",
            connect_args={"check_same_thread": False, "timeout": 30},
            future=True,
        )

        @event.listens_for(engine, "connect")
        def _set_sqlite_pragmas(dbapi_connection, _connection_record) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA busy_timeout=30000")
            cursor.close()

    TestingSessionLocal = sessionmaker(
        autocommit=False,
        autoflush=False,
        expire_on_commit=False,
        bind=engine,
    )
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)

    with TestingSessionLocal() as seed_db:
        seed_database(seed_db)

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    client = TestClient(app)
    try:
        yield client, TestingSessionLocal
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_health_and_seed_idempotency(test_env):
    client, session_factory = test_env

    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"

    # Re-running seed must insert 0 duplicate rows
    with session_factory() as db:
        inserted = seed_database(db)
    assert all(count == 0 for count in inserted.values())

    assert len(client.get("/api/v1/campuses").json()) == 2
    assert len(client.get("/api/v1/canteens").json()) == 3
    assert len(client.get("/api/v1/categories").json()) == 6
    assert client.get("/api/v1/foods").json()["total"] == 10
    assert len(client.get("/api/v1/inventory").json()) == 10


def test_opening_hours_evaluation_and_validation(test_env):
    client, _ = test_env

    open_resp = client.get("/api/v1/canteens/CAN001/status", params={"at_time": OPEN_TIME})
    assert open_resp.status_code == 200
    assert open_resp.json()["is_open_now"] is True
    assert open_resp.json()["status_reason"] == "OPEN"

    late_resp = client.get("/api/v1/canteens/CAN001/status", params={"at_time": AFTER_HOURS})
    assert late_resp.status_code == 200
    assert late_resp.json()["is_open_now"] is False
    assert late_resp.json()["status_reason"] == "OUTSIDE_OPERATING_HOURS"

    sun_resp = client.get("/api/v1/canteens/CAN001/status", params={"at_time": SUNDAY_TIME})
    assert sun_resp.status_code == 200
    assert sun_resp.json()["is_open_now"] is False
    assert sun_resp.json()["status_reason"] == "CLOSED_TODAY"

    # Invalid hours: opening_time >= closing_time
    bad_hours = client.put(
        "/api/v1/canteens/CAN001/hours/MONDAY",
        json={
            "day_of_week": "MONDAY",
            "opening_time": "20:00",
            "closing_time": "08:00",
            "is_closed": False,
        },
    )
    assert bad_hours.status_code == 422

    # Valid update for Sunday opening
    good_hours = client.put(
        "/api/v1/canteens/CAN001/hours/SUNDAY",
        json={
            "day_of_week": "SUNDAY",
            "opening_time": "09:00",
            "closing_time": "15:00",
            "is_closed": False,
        },
    )
    assert good_hours.status_code == 200
    assert client.get("/api/v1/canteens/CAN001/status", params={"at_time": SUNDAY_TIME}).json()["is_open_now"] is True


def test_db_backed_availability_and_filtering(test_env):
    client, _ = test_env

    # FOOD004 (Chicken Biryani) is flagged is_available=True in catalog, but stock is 0 in DB
    biryani = client.get("/api/v1/foods/FOOD004/availability", params={"at_time": OPEN_TIME}).json()
    assert biryani["is_available"] is True
    assert biryani["quantity_available"] == 0
    assert biryani["stock_status"] == "OUT_OF_STOCK"
    assert biryani["is_orderable"] is False
    assert biryani["availability_reason"] == "OUT_OF_STOCK"

    # During open hours, 9 of 10 seeded items are orderable (all except FOOD004)
    open_page = client.get(
        "/api/v1/foods",
        params={"orderable_only": True, "at_time": OPEN_TIME},
    ).json()
    assert open_page["total"] == 9
    assert all(item["food_id"] != "FOOD004" for item in open_page["items"])

    # Outside hours, 0 items are orderable when enforce_hours=True
    closed_page = client.get(
        "/api/v1/foods",
        params={"orderable_only": True, "at_time": AFTER_HOURS, "enforce_hours": True},
    ).json()
    assert closed_page["total"] == 0

    # Campus + veg + max_price filtering
    filtered = client.get(
        "/api/v1/foods",
        params={"campus_id": "CAMP001", "is_vegetarian": True, "max_price": 50},
    ).json()
    assert {item["food_id"] for item in filtered["items"]} == {"FOOD001", "FOOD005", "FOOD006", "FOOD007"}

    # Owner manually disables FOOD001 -> must become MANUALLY_UNAVAILABLE despite stock=50
    toggled = client.patch("/api/v1/foods/FOOD001/availability", json={"is_available": False})
    assert toggled.status_code == 200
    assert toggled.json()["is_orderable"] is False
    assert toggled.json()["availability_reason"] == "MANUALLY_UNAVAILABLE"

    # Deactivating campus cascades availability check
    client.patch("/api/v1/campuses/CAMP002", json={"is_active": False})
    campus_item = client.get("/api/v1/foods/FOOD008/availability", params={"at_time": OPEN_TIME}).json()
    assert campus_item["is_orderable"] is False
    assert campus_item["availability_reason"] == "CAMPUS_INACTIVE"


def test_food_and_category_crud_validation(test_env):
    client, _ = test_env

    # Deleting a category in use must return 409
    assert client.delete("/api/v1/categories/CAT001").status_code == 409

    # Create a new food item with initial inventory in a single transaction
    created = client.post(
        "/api/v1/foods",
        json={
            "canteen_id": "CAN001",
            "category_id": "CAT001",
            "food_name": "Pongal",
            "description": "Ghee ven pongal with chutney",
            "image_url": "https://example.com/images/pongal.jpg",
            "price": "55.00",
            "is_vegetarian": True,
            "initial_quantity": 7,
            "low_stock_threshold": 10,
        },
    )
    assert created.status_code == 201
    body = created.json()
    food_id = body["food_id"]
    assert body["stock_status"] == "LOW_STOCK"
    assert body["quantity_available"] == 7

    # Duplicate name within same canteen -> 409
    dup = client.post(
        "/api/v1/foods",
        json={
            "canteen_id": "CAN001",
            "category_id": "CAT001",
            "food_name": "Pongal",
            "price": "60.00",
        },
    )
    assert dup.status_code == 409

    # Validation errors for negative price / invalid image_url
    bad = client.post(
        "/api/v1/foods",
        json={
            "canteen_id": "CAN001",
            "category_id": "CAT001",
            "food_name": "Bad Item",
            "image_url": "ftp://invalid.local/img.png",
            "price": -10,
        },
    )
    assert bad.status_code == 422

    # Update & delete
    patched = client.patch(f"/api/v1/foods/{food_id}", json={"price": "65.50"})
    assert patched.status_code == 200
    assert float(patched.json()["price"]) == 65.50

    assert client.delete(f"/api/v1/foods/{food_id}").status_code == 204
    assert client.get(f"/api/v1/foods/{food_id}").status_code == 404
    assert client.get(f"/api/v1/inventory/{food_id}").status_code == 404


def test_inventory_set_adjust_and_optimistic_locking(test_env):
    client, _ = test_env

    # FOOD003 starts at qty=8, threshold=10, status=LOW_STOCK, version=1
    inv = client.get("/api/v1/inventory/FOOD003").json()
    assert inv["stock_status"] == "LOW_STOCK"
    assert inv["version"] == 1

    # Zero-delta adjustment must fail validation
    zero = client.patch("/api/v1/inventory/FOOD003/adjust", json={"delta": 0})
    assert zero.status_code == 422

    # Restock by +10 -> 18 (IN_STOCK, version=2)
    restocked = client.patch("/api/v1/inventory/FOOD003/adjust", json={"delta": 10, "reason": "Morning batch"})
    assert restocked.status_code == 200
    assert restocked.json()["quantity_available"] == 18
    assert restocked.json()["stock_status"] == "IN_STOCK"
    assert restocked.json()["version"] == 2

    # Stale expected_version must fail with 409 Conflict
    stale = client.put(
        "/api/v1/inventory/FOOD003",
        json={"quantity_available": 50, "expected_version": 1},
    )
    assert stale.status_code == 409

    # Over-deduction must fail with 409 and never go negative
    over = client.patch("/api/v1/inventory/FOOD003/adjust", json={"delta": -25})
    assert over.status_code == 409
    assert client.get("/api/v1/inventory/FOOD003").json()["quantity_available"] == 18

    # Exact update with matching version succeeds
    updated = client.put(
        "/api/v1/inventory/FOOD003",
        json={"quantity_available": 0, "expected_version": 2},
    )
    assert updated.status_code == 200
    assert updated.json()["stock_status"] == "OUT_OF_STOCK"
    assert updated.json()["version"] == 3


def test_concurrent_stock_deductions_never_oversell(test_env):
    client, _ = test_env

    # FOOD009 (French Fries) starts with quantity_available = 5
    initial = client.get("/api/v1/inventory/FOOD009").json()
    assert initial["quantity_available"] == 5

    def deduct_one(_idx: int) -> int:
        resp = client.patch("/api/v1/inventory/FOOD009/adjust", json={"delta": -1})
        return resp.status_code

    with ThreadPoolExecutor(max_workers=10) as pool:
        statuses = list(pool.map(deduct_one, range(10)))

    assert statuses.count(200) == 5
    assert statuses.count(409) == 5

    final_inv = client.get("/api/v1/inventory/FOOD009").json()
    assert final_inv["quantity_available"] == 0
    assert final_inv["stock_status"] == "OUT_OF_STOCK"


def test_batch_deduct_atomicity_and_release(test_env):
    client, _ = test_env

    # FOOD001 has 50, FOOD004 has 0 -> entire batch must roll back
    failed = client.post(
        "/api/v1/inventory/batch-deduct",
        json={
            "items": [
                {"food_id": "FOOD001", "quantity": 5},
                {"food_id": "FOOD004", "quantity": 1},
            ]
        },
    )
    assert failed.status_code == 409
    assert client.get("/api/v1/inventory/FOOD001").json()["quantity_available"] == 50

    # Valid batch deduct
    ok = client.post(
        "/api/v1/inventory/batch-deduct",
        json={
            "items": [
                {"food_id": "FOOD002", "quantity": 5},
                {"food_id": "FOOD001", "quantity": 10},
            ]
        },
    )
    assert ok.status_code == 200
    assert client.get("/api/v1/inventory/FOOD001").json()["quantity_available"] == 40
    assert client.get("/api/v1/inventory/FOOD002").json()["quantity_available"] == 25

    # Release back on order cancellation
    rel = client.post(
        "/api/v1/inventory/batch-release",
        json={
            "items": [
                {"food_id": "FOOD001", "quantity": 10},
                {"food_id": "FOOD002", "quantity": 5},
            ]
        },
    )
    assert rel.status_code == 200
    assert client.get("/api/v1/inventory/FOOD001").json()["quantity_available"] == 50
    assert client.get("/api/v1/inventory/FOOD002").json()["quantity_available"] == 30


def test_canteen_owner_dashboard_metrics(test_env):
    client, _ = test_env

    dash = client.get(
        "/api/v1/canteens/CAN001/dashboard",
        params={"at_time": OPEN_TIME, "enforce_hours": True},
    )
    assert dash.status_code == 200
    data = dash.json()
    assert data["canteen_id"] == "CAN001"
    assert data["is_open_now"] is True
    assert data["total_food_items"] == 4
    assert data["orderable_items"] == 3
    assert data["in_stock_count"] == 2
    assert data["low_stock_count"] == 1
    assert data["out_of_stock_count"] == 1
    assert data["total_units_in_stock"] == 88  # 50 + 30 + 8 + 0
    alert_ids = [a["food_id"] for a in data["low_stock_alerts"]]
    assert alert_ids == ["FOOD004", "FOOD003"]
    assert len(data["category_breakdown"]) == 3

    # Cross-canteen alerts endpoint
    alerts = client.get("/api/v1/inventory/alerts").json()
    assert [a["food_id"] for a in alerts] == ["FOOD004", "FOOD009", "FOOD003"]
