from datetime import timedelta
from zoneinfo import ZoneInfo

from app.core import clock


def student(user_id: int = 1) -> dict:
    return {"X-Dev-User-Id": str(user_id), "X-Dev-Role": "student"}


def staff(canteen_id: int = 1, user_id: int = 500) -> dict:
    return {"X-Dev-User-Id": str(user_id), "X-Dev-Role": "staff", "X-Dev-Canteen-Id": str(canteen_id)}


def pickup(hour: int = 12, minute: int = 0, days: int = 1) -> str:
    tz = ZoneInfo("Asia/Kolkata")
    t = (clock.utcnow().astimezone(tz) + timedelta(days=days)).replace(hour=hour, minute=minute, second=0, microsecond=0)
    return t.isoformat()


def fill_cart(client, user_id: int, items: dict[int, int]) -> None:
    for food_item_id, qty in items.items():
        r = client.post("/api/cart/items", json={"food_item_id": food_item_id, "quantity": qty}, headers=student(user_id))
        assert r.status_code == 201, r.text


def do_checkout(client, user_id: int = 1, canteen_id: int = 1, pickup_time: str | None = None, key: str | None = None):
    headers = student(user_id)
    if key:
        headers["Idempotency-Key"] = key
    return client.post(
        "/api/checkout", json={"canteen_id": canteen_id, "pickup_time": pickup_time or pickup()}, headers=headers
    )


def place_order(client, user_id: int = 1, items: dict[int, int] | None = None, canteen_id: int = 1) -> dict:
    fill_cart(client, user_id, items or {1: 1})
    r = do_checkout(client, user_id, canteen_id)
    assert r.status_code == 201, r.text
    return r.json()
